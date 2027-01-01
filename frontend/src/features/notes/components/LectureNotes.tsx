import {
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock3,
  FileText,
  Loader2,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatDateTime } from '@/lib/formatters';
import { useLectureProcessingQuery } from '@/features/lectures/hooks/useLectureProcessing';
import { useLectureTranscriptQuery } from '@/features/lectures/hooks/useLectureTranscript';
import { isLectureProcessingActive } from '@/features/lectures/lib/lectureValidation';
import {
  PROCESSING_STATUS_META,
  getProcessingStageLabel,
  getProcessingStatusMessage,
} from '@/features/lectures/lib/processing';
import { isTranscriptTextEmpty } from '@/features/lectures/lib/transcript';
import type { Lecture } from '@/features/lectures/types';
import {
  noteKeys,
  useGenerateLectureNotesMutation,
  useLectureNotesQuery,
} from '../hooks/useNotes';
import {
  NOTES_PAGE_SIZE,
  getNoteGenerationError,
  getNotesListError,
} from '../lib/notes';
import { listLectureNotes } from '../services/notesService';
import type { LectureNoteListData, NoteSourceRef } from '../types';
import { NoteDetail } from './NoteDetail';

interface LectureNotesProps {
  lecture: Lecture;
  subjectName: string;
  onNavigateToSource?: (source: NoteSourceRef) => void;
}

const FIRST_PAGE_PARAMS = { limit: NOTES_PAGE_SIZE, offset: 0 } as const;

interface GenerationPendingState {
  baselineIds: Set<string> | null;
  baselineTotal: number | null;
}

interface GenerationOutcome {
  tone: 'success' | 'info' | 'warning';
  message: string;
}

function NotesListLoading() {
  return (
    <div role="status" aria-label="Loading notes" className="space-y-3">
      <span className="sr-only">Loading note versions…</span>
      {[0, 1].map((item) => (
        <div
          key={item}
          className="space-y-3 rounded-2xl border border-border/70 p-4 sm:p-5"
        >
          <div className="flex items-center gap-2">
            <Skeleton className="h-5 w-24 rounded-full" />
            <Skeleton className="h-5 w-20 rounded-full" />
          </div>
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-28" />
        </div>
      ))}
    </div>
  );
}

export function LectureNotes({
  lecture,
  subjectName,
  onNavigateToSource,
}: LectureNotesProps) {
  const queryClient = useQueryClient();
  const lectureId = lecture.id;
  const processingQuery = useLectureProcessingQuery({
    lectureId,
    subjectId: lecture.subject_id,
    hasUploadedAudio: lecture.processing_status !== 'awaiting_upload',
  });
  const processing = processingQuery.data;
  const status = processing?.processing_status ?? lecture.processing_status;
  const stage = processing?.processing_stage ?? null;
  const isReady = status === 'ready';
  const isActive = isLectureProcessingActive(status);

  const transcriptQuery = useLectureTranscriptQuery({
    lectureId,
    enabled: isReady,
  });
  const transcript = transcriptQuery.data;

  const [offset, setOffset] = useState(0);
  const [includeDefinitions, setIncludeDefinitions] = useState(true);
  const [selectedNoteId, setSelectedNoteId] = useState<string | null>(null);
  const [generationPending, setGenerationPending] = useState(false);
  const [generationOutcome, setGenerationOutcome] =
    useState<GenerationOutcome | null>(null);

  const generateMutation = useGenerateLectureNotesMutation();
  const generateInFlightRef = useRef(false);
  const pendingGenerationRef = useRef<GenerationPendingState | null>(null);
  const previousStatusRef = useRef<typeof status | null>(null);

  const listParams = useMemo(
    () => ({ limit: NOTES_PAGE_SIZE, offset }),
    [offset],
  );
  const notesQuery = useLectureNotesQuery({ lectureId, params: listParams });
  const noteItems = notesQuery.data?.items ?? [];
  const pagination = notesQuery.data?.pagination;
  const totalNotes = pagination?.total ?? 0;
  const pageLimit = pagination?.limit ?? NOTES_PAGE_SIZE;
  const hasNotes = totalNotes > 0 || noteItems.length > 0;

  const transcriptReady =
    isReady &&
    transcriptQuery.isSuccess &&
    transcript !== undefined &&
    transcript !== null &&
    !isTranscriptTextEmpty(transcript);
  const canGenerate =
    transcriptReady && !isActive && !generateMutation.isPending;

  // Reset local UI state when the workspace switches to another lecture.
  useEffect(() => {
    setOffset(0);
    setSelectedNoteId(null);
    setGenerationPending(false);
    setGenerationOutcome(null);
    setIncludeDefinitions(true);
    pendingGenerationRef.current = null;
    previousStatusRef.current = null;
  }, [lectureId]);

  // Open the newest returned version by default.
  useEffect(() => {
    if (selectedNoteId || noteItems.length === 0) {
      return;
    }
    setSelectedNoteId(noteItems[0]!.id);
  }, [noteItems, selectedNoteId]);

  // Keep the shared processing timeline visible and refresh the notes list
  // only after the backend processing state reaches ready.
  useEffect(() => {
    const previousStatus = previousStatusRef.current;
    previousStatusRef.current = status;

    if (status === 'failed') {
      pendingGenerationRef.current = null;
      setGenerationPending(false);
      return;
    }

    if (status !== 'ready') {
      return;
    }

    const pending = pendingGenerationRef.current;

    if (!pending) {
      if (previousStatus !== null && previousStatus !== 'ready') {
        void queryClient.invalidateQueries({
          queryKey: noteKeys.lectureLists(lectureId),
        });
      }
      return;
    }

    pendingGenerationRef.current = null;
    setGenerationPending(false);
    let cancelled = false;

    void (async () => {
      try {
        const fresh = await queryClient.fetchQuery<LectureNoteListData>({
          queryKey: noteKeys.list(lectureId, FIRST_PAGE_PARAMS),
          queryFn: ({ signal }) =>
            listLectureNotes(lectureId, FIRST_PAGE_PARAMS, signal),
          staleTime: 0,
        });

        if (cancelled) {
          return;
        }

        queryClient.setQueryData(
          noteKeys.list(lectureId, FIRST_PAGE_PARAMS),
          fresh,
        );
        setOffset(0);

        const newNote = pending.baselineIds
          ? fresh.items.find((item) => !pending.baselineIds!.has(item.id))
          : undefined;

        if (newNote) {
          setSelectedNoteId(newNote.id);
          setGenerationOutcome({
            tone: 'success',
            message:
              'Notes generation finished. A new note version was returned by the server and is open below.',
          });
          return;
        }

        if (pending.baselineIds) {
          setGenerationOutcome({
            tone: 'warning',
            message:
              'Processing is ready, but no new note record was returned by the server. Earlier versions are unchanged. Refresh the notes list to check again.',
          });
          return;
        }

        setGenerationOutcome({
          tone: 'info',
          message: 'Processing is ready. The notes list was refreshed from the server.',
        });
      } catch {
        if (!cancelled) {
          setGenerationOutcome({
            tone: 'warning',
            message:
              'Processing is ready, but the notes list could not be refreshed. The last known versions are shown. Use Try again in Note versions.',
          });
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [lectureId, queryClient, status]);

  function captureGenerationBaseline(): GenerationPendingState {
    const cachedLists = queryClient.getQueriesData<LectureNoteListData>({
      queryKey: noteKeys.lectureLists(lectureId),
    });
    const ids = new Set<string>();
    let total: number | null = null;
    let foundList = false;

    for (const [, data] of cachedLists) {
      if (!data) {
        continue;
      }
      foundList = true;
      total = Math.max(total ?? 0, data.pagination.total);
      for (const item of data.items) {
        ids.add(item.id);
      }
    }

    if (!foundList) {
      return { baselineIds: null, baselineTotal: null };
    }

    return { baselineIds: ids, baselineTotal: total };
  }

  function handleGenerate() {
    if (
      generateInFlightRef.current ||
      generateMutation.isPending ||
      !canGenerate ||
      !transcriptReady
    ) {
      return;
    }

    generateInFlightRef.current = true;
    generateMutation.reset();
    setGenerationOutcome(null);
    const baseline = captureGenerationBaseline();

    generateMutation.mutate(
      {
        lectureId,
        subjectId: lecture.subject_id,
        include_definitions: includeDefinitions,
      },
      {
        onSuccess: () => {
          generateInFlightRef.current = false;
          pendingGenerationRef.current = baseline;
          setGenerationPending(true);
          setOffset(0);
        },
        onError: () => {
          generateInFlightRef.current = false;
          pendingGenerationRef.current = null;
          setGenerationPending(false);
        },
      },
    );
  }

  const generationError = generateMutation.isError
    ? getNoteGenerationError(generateMutation.error)
    : null;
  const listError = notesQuery.isError
    ? getNotesListError(notesQuery.error)
    : null;
  const stageLabel = stage ? getProcessingStageLabel(stage, status) : null;

  function renderGenerationHelp() {
    if (status === 'awaiting_upload') {
      return (
        <>
          Upload a recording first. Notes can be generated after the transcript
          is ready. Open the{' '}
          <a
            href="#lecture-audio-heading"
            className="font-medium text-primary underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            Lecture audio
          </a>{' '}
          section to add one.
        </>
      );
    }

    if (status === 'failed') {
      return (
        <>
          The latest processing run failed, so a current transcript is not
          available. Use the{' '}
          <a
            href="#lecture-processing-heading"
            className="font-medium text-primary underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            Lecture processing
          </a>{' '}
          section for details or to retry.
        </>
      );
    }

    if (isActive) {
      return (
        <>
          Generation is unavailable while processing is in progress. The
          current status is shown above. Wait for processing to finish.
        </>
      );
    }

    if (isReady && transcriptQuery.isPending) {
      return 'Checking that the transcript is ready…';
    }

    if (isReady && transcriptQuery.isError) {
      return (
        <>
          A valid transcript is required before notes can be generated. Open
          the{' '}
          <a
            href="#lecture-transcript-heading"
            className="font-medium text-primary underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
          >
            Transcript
          </a>{' '}
          section to check its status.
        </>
      );
    }

    if (isReady && transcript && isTranscriptTextEmpty(transcript)) {
      return 'The transcript has no readable text, so notes cannot be generated.';
    }

    if (canGenerate) {
      return 'Notes can be generated from the latest ready transcript. Each request creates a new note version, and earlier versions stay available.';
    }

    return 'A ready transcript is required before notes can be generated.';
  }

  function renderEmptyState() {
    if (canGenerate) {
      return (
        <div className="rounded-2xl border border-dashed border-border bg-muted/20 p-6 text-center">
          <FileText
            className="mx-auto size-8 text-muted-foreground"
            aria-hidden="true"
          />
          <h4 className="mt-3 text-sm font-semibold text-foreground">
            No notes yet
          </h4>
          <p className="mx-auto mt-1 max-w-md text-sm leading-6 text-muted-foreground">
            Generate notes to create the first version from the ready
            transcript. It will include a summary, key points, optional
            definitions, and source timestamps.
          </p>
        </div>
      );
    }

    return (
      <div className="rounded-2xl border border-dashed border-border bg-muted/20 p-6 text-center">
        <FileText
          className="mx-auto size-8 text-muted-foreground"
          aria-hidden="true"
        />
        <h4 className="mt-3 text-sm font-semibold text-foreground">
          No notes yet
        </h4>
        <p className="mx-auto mt-1 max-w-md text-sm leading-6 text-muted-foreground">
          {status === 'awaiting_upload'
            ? 'Upload a recording and wait for the transcript. Then you can generate notes.'
            : isActive
              ? 'Notes are not available until processing is ready. This page updates automatically.'
              : 'A ready transcript is required before notes can be generated.'}
        </p>
      </div>
    );
  }

  return (
    <section
      id="lecture-notes-section"
      aria-labelledby="lecture-notes-heading"
      className="scroll-mt-24 overflow-hidden rounded-2xl border border-border/80 bg-card shadow-card"
    >
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3.5">
            <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/15">
              <Sparkles className="size-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2
                id="lecture-notes-heading"
                className="text-lg font-semibold tracking-[-0.015em] text-foreground"
              >
                Notes and summaries
              </h2>
              <p className="mt-1 break-words text-sm leading-6 text-muted-foreground [overflow-wrap:anywhere]">
                {lecture.title} · {subjectName}
              </p>
            </div>
          </div>

          {notesQuery.data ? (
            <Badge variant="outline" className="px-2.5 py-1">
              <BookOpen aria-hidden="true" />
              {totalNotes} {totalNotes === 1 ? 'version' : 'versions'}
            </Badge>
          ) : null}
        </div>
      </div>

      <div className="space-y-6 p-5 sm:p-6">
        <div className="space-y-4 rounded-2xl border border-border/70 bg-muted/15 p-4 sm:p-5">
          <div className="space-y-1.5">
            <h3 className="text-sm font-semibold text-foreground">
              {hasNotes ? 'Generate a new version' : 'Generate notes'}
            </h3>
            <p className="text-sm leading-6 text-muted-foreground">
              ClassSathi asks the server to generate study notes from the
              latest ready transcript. The server returns a summary, key
              points, optional definitions, and source timestamps. Generation
              runs as a background job, so queued notes are not ready until the
              server reports completion and returns a note record.
            </p>
          </div>

          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex min-w-0 items-start gap-2.5">
              <input
                id="notes-include-definitions"
                type="checkbox"
                checked={includeDefinitions}
                onChange={(event) =>
                  setIncludeDefinitions(event.target.checked)
                }
                disabled={!canGenerate || generateMutation.isPending}
                className="mt-0.5 size-4 shrink-0 rounded border-input accent-primary outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-50"
              />
              <div className="min-w-0 space-y-1">
                <label
                  htmlFor="notes-include-definitions"
                  className="text-sm font-medium text-foreground"
                >
                  Include definitions
                </label>
                <p className="text-xs leading-5 text-muted-foreground">
                  When enabled, the server asks the AI service for key terms and
                  their meanings. When disabled, definitions are omitted.
                </p>
              </div>
            </div>

            <Button
              type="button"
              onClick={handleGenerate}
              disabled={!canGenerate || generateMutation.isPending}
              aria-describedby="notes-generate-help"
              className="w-full shrink-0 sm:w-auto"
            >
              {generateMutation.isPending ? (
                <Loader2
                  className="animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
              ) : (
                <Sparkles aria-hidden="true" />
              )}
              {generateMutation.isPending
                ? 'Requesting notes…'
                : hasNotes
                  ? 'Generate new version'
                  : 'Generate notes'}
            </Button>
          </div>

          <p
            id="notes-generate-help"
            className="text-xs leading-5 text-muted-foreground"
          >
            {renderGenerationHelp()}
          </p>

          {generationError ? (
            <FormAlert tone="error">
              <p>{generationError.message}</p>
              {generationError.requestId ? (
                <p className="mt-1 text-xs opacity-80">
                  Request ID: {generationError.requestId}
                </p>
              ) : null}
            </FormAlert>
          ) : null}

          {isActive ? (
            <div
              role="status"
              aria-live="polite"
              className="rounded-2xl border border-primary/25 bg-primary/[0.06] p-4 sm:p-5"
            >
              <div className="flex items-start gap-3">
                <Loader2
                  className="mt-0.5 size-5 shrink-0 animate-spin text-primary motion-reduce:animate-none"
                  aria-hidden="true"
                />
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-foreground">
                    {PROCESSING_STATUS_META[status].label}
                    {processingQuery.data ? '' : ' (last known state)'}
                  </p>
                  <p className="mt-1 text-sm leading-6 text-muted-foreground">
                    {generationPending || status === 'generating_notes'
                      ? status === 'generating_notes'
                        ? 'The server is generating notes from the latest transcript. Notes are not ready yet.'
                        : 'The notes request is in progress. Notes are not ready yet. The server reported the current status below.'
                      : getProcessingStatusMessage(status, stage)}
                  </p>
                  {stageLabel ? (
                    <p className="mt-1 text-xs leading-5 text-muted-foreground">
                      Stage: {stageLabel}
                    </p>
                  ) : null}
                </div>
              </div>
            </div>
          ) : null}

          {processingQuery.isError ? (
            <FormAlert tone="warning">
              <p>
                Could not check the latest processing status. The last known
                state is shown, and ClassSathi will try again automatically. A
                temporary outage is not a failed notes generation.
              </p>
            </FormAlert>
          ) : null}

          {generationOutcome ? (
            <FormAlert
              tone={
                generationOutcome.tone === 'warning' ? 'warning' : 'info'
              }
            >
              <p>{generationOutcome.message}</p>
            </FormAlert>
          ) : null}

          {status === 'failed' ? (
            <FormAlert tone="error">
              <p className="font-medium">New notes cannot be generated yet</p>
              <p className="mt-1">
                The latest processing run failed, so the current transcript is
                not ready. Earlier note versions are unchanged. Use the Lecture
                processing section to see details or retry.
              </p>
            </FormAlert>
          ) : null}
        </div>

        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-foreground">
                Note versions
              </h3>
              <p className="mt-0.5 text-xs leading-5 text-muted-foreground">
                Versions returned by the server, newest first.
              </p>
            </div>
            {pagination && totalNotes > 0 ? (
              <p className="text-xs tabular-nums text-muted-foreground">
                Showing {Math.min(offset + 1, totalNotes)}–
                {Math.min(offset + noteItems.length, totalNotes)} of{' '}
                {totalNotes}
              </p>
            ) : null}
          </div>

          {!isReady && noteItems.length > 0 ? (
            <FormAlert tone="warning">
              <p>
                Processing is not ready. The versions below were returned by
                the server as earlier note versions and are shown as history.
                New notes will appear after processing is ready.
              </p>
            </FormAlert>
          ) : null}

          {notesQuery.isPending ? (
            <NotesListLoading />
          ) : notesQuery.isError ? (
            <div className="space-y-3">
              <FormAlert tone="error">
                <p>{listError?.message}</p>
                {listError?.requestId ? (
                  <p className="mt-1 text-xs opacity-80">
                    Request ID: {listError.requestId}
                  </p>
                ) : null}
              </FormAlert>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  void notesQuery.refetch();
                }}
                disabled={notesQuery.isFetching}
              >
                {notesQuery.isFetching ? (
                  <Loader2
                    className="animate-spin motion-reduce:animate-none"
                    aria-hidden="true"
                  />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                {notesQuery.isFetching ? 'Trying again…' : 'Try again'}
              </Button>
            </div>
          ) : noteItems.length === 0 ? (
            renderEmptyState()
          ) : (
            <>
              <ul
                aria-label="Note versions"
                aria-busy={notesQuery.isFetching}
                className="space-y-3"
              >
                {noteItems.map((note) => {
                  const isSelected = note.id === selectedNoteId;
                  return (
                    <li
                      key={note.id}
                      className="rounded-2xl border border-border/70 bg-card p-4 transition-colors sm:p-5"
                    >
                      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 space-y-2">
                          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                            <span className="inline-flex items-center gap-1.5">
                              <Clock3 className="size-3.5" aria-hidden="true" />
                              Saved {formatDateTime(note.created_at)}
                            </span>
                            <span className="inline-flex items-center gap-1.5">
                              <CheckCircle2
                                className="size-3.5 text-secondary-foreground"
                                aria-hidden="true"
                              />
                              {note.key_points.length}{' '}
                              {note.key_points.length === 1
                                ? 'key point'
                                : 'key points'}
                            </span>
                            <span>
                              {note.definitions.length > 0
                                ? `Definitions included (${note.definitions.length})`
                                : 'No definitions'}
                            </span>
                          </div>
                          <p className="line-clamp-3 whitespace-pre-wrap break-words text-sm leading-6 text-foreground [overflow-wrap:anywhere]">
                            {note.summary}
                          </p>
                        </div>

                        <Button
                          type="button"
                          variant={isSelected ? 'secondary' : 'outline'}
                          size="sm"
                          onClick={() => setSelectedNoteId(note.id)}
                          aria-pressed={isSelected}
                          aria-controls="note-detail-panel"
                          className="w-full shrink-0 sm:w-auto"
                        >
                          <BookOpen aria-hidden="true" />
                          {isSelected ? 'Reading' : 'Open note'}
                        </Button>
                      </div>
                    </li>
                  );
                })}
              </ul>

              {totalNotes > pageLimit ? (
                <nav
                  aria-label="Note versions pagination"
                  className="flex flex-col gap-3 border-t border-border/70 pt-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <p className="text-xs tabular-nums text-muted-foreground">
                    Page {Math.floor(offset / pageLimit) + 1} of{' '}
                    {Math.max(1, Math.ceil(totalNotes / pageLimit))}
                  </p>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() =>
                        setOffset(Math.max(0, offset - pageLimit))
                      }
                      disabled={offset === 0 || notesQuery.isFetching}
                    >
                      <ChevronLeft aria-hidden="true" />
                      Previous
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setOffset(offset + pageLimit)}
                      disabled={
                        offset + pageLimit >= totalNotes ||
                        notesQuery.isFetching
                      }
                    >
                      Next
                      <ChevronRight aria-hidden="true" />
                    </Button>
                  </div>
                </nav>
              ) : null}
            </>
          )}

          {notesQuery.isFetching && !notesQuery.isPending ? (
            <p
              role="status"
              className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
            >
              <Loader2
                className="size-3.5 animate-spin motion-reduce:animate-none"
                aria-hidden="true"
              />
              Refreshing note versions…
            </p>
          ) : null}
        </div>

        {selectedNoteId ? (
          <div id="note-detail-panel">
            <NoteDetail
              key={selectedNoteId}
              noteId={selectedNoteId}
              lectureTitle={lecture.title}
              subjectName={subjectName}
              transcript={transcript}
              onNavigateToSource={onNavigateToSource}
            />
          </div>
        ) : null}
      </div>
    </section>
  );
}
