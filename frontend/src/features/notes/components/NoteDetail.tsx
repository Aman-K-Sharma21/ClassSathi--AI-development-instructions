import {
  Clock3,
  FileText,
  Lightbulb,
  ListChecks,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatDateTime } from '@/lib/formatters';
import {
  findMatchingTranscriptSegmentIndex,
  formatTranscriptSegmentTime,
} from '@/features/lectures/lib/transcript';
import type { LectureTranscript } from '@/features/lectures/types';
import { useNoteDetailQuery } from '../hooks/useNotes';
import { getNoteDetailError } from '../lib/notes';
import type { NoteSourceRef } from '../types';

interface NoteDetailProps {
  noteId: string;
  lectureTitle: string;
  subjectName: string;
  transcript?: LectureTranscript | null;
  onNavigateToSource?: (source: NoteSourceRef) => void;
}

function NoteDetailLoading() {
  return (
    <div role="status" aria-label="Loading note" className="space-y-4">
      <span className="sr-only">Loading note…</span>
      <div className="flex flex-wrap gap-2">
        <Skeleton className="h-6 w-40 rounded-full" />
        <Skeleton className="h-6 w-32 rounded-full" />
      </div>
      <div className="space-y-2">
        <Skeleton className="h-5 w-28" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-4/5" />
      </div>
      <div className="space-y-2">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-10/12" />
        <Skeleton className="h-4 w-3/4" />
      </div>
    </div>
  );
}

export function NoteDetail({
  noteId,
  lectureTitle,
  subjectName,
  transcript,
  onNavigateToSource,
}: NoteDetailProps) {
  const noteQuery = useNoteDetailQuery({ noteId });
  const note = noteQuery.data;

  if (noteQuery.isPending) {
    return <NoteDetailLoading />;
  }

  if (noteQuery.isError) {
    const error = getNoteDetailError(noteQuery.error);

    return (
      <div className="space-y-3">
        <FormAlert tone="error">
          <p>{error.message}</p>
          {error.requestId ? (
            <p className="mt-1 text-xs opacity-80">
              Request ID: {error.requestId}
            </p>
          ) : null}
        </FormAlert>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            void noteQuery.refetch();
          }}
          disabled={noteQuery.isFetching}
        >
          {noteQuery.isFetching ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden="true"
            />
          ) : (
            <RefreshCw aria-hidden="true" />
          )}
          {noteQuery.isFetching ? 'Trying again…' : 'Try again'}
        </Button>
      </div>
    );
  }

  if (!note) {
    return null;
  }

  return (
    <article
      aria-labelledby="note-detail-heading"
      className="space-y-6 rounded-2xl border border-border/70 bg-muted/15 p-4 sm:p-6"
    >
      <header className="space-y-3 border-b border-border/70 pb-5">
        <div className="flex items-start gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/15">
            <FileText className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
              Note reading
            </p>
            <h3
              id="note-detail-heading"
              className="mt-0.5 text-base font-semibold tracking-[-0.01em] text-foreground"
            >
              {lectureTitle}
            </h3>
            <p className="mt-1 break-words text-sm leading-6 text-muted-foreground [overflow-wrap:anywhere]">
              {subjectName}
            </p>
          </div>
        </div>
        <dl className="flex flex-wrap gap-x-6 gap-y-2 text-xs text-muted-foreground">
          <div className="flex items-center gap-1.5">
            <dt>Saved</dt>
            <dd className="font-medium text-foreground">
              {formatDateTime(note.created_at)}
            </dd>
          </div>
          <div className="flex items-center gap-1.5">
            <dt>Lecture</dt>
            <dd className="break-words font-medium text-foreground [overflow-wrap:anywhere]">
              {lectureTitle}
            </dd>
          </div>
        </dl>
      </header>

      <section aria-labelledby="note-summary-heading" className="space-y-3">
        <h4
          id="note-summary-heading"
          className="flex items-center gap-2 text-sm font-semibold text-foreground"
        >
          <FileText className="size-4 text-primary" aria-hidden="true" />
          Summary
        </h4>
        <p className="min-w-0 whitespace-pre-wrap break-words text-[15px] leading-8 text-foreground [overflow-wrap:anywhere] sm:text-base">
          {note.summary}
        </p>
      </section>

      <section aria-labelledby="note-key-points-heading" className="space-y-3">
        <h4
          id="note-key-points-heading"
          className="flex items-center gap-2 text-sm font-semibold text-foreground"
        >
          <ListChecks className="size-4 text-primary" aria-hidden="true" />
          Key points
        </h4>
        <ul aria-label="Key points" className="space-y-3">
          {note.key_points.map((point, index) => (
            <li
              key={`${index}-${point.length}`}
              className="flex items-start gap-3 rounded-xl border border-border/60 bg-card/70 px-3.5 py-3"
            >
              <span
                aria-hidden="true"
                className="mt-2 size-1.5 shrink-0 rounded-full bg-primary"
              />
              <p className="min-w-0 whitespace-pre-wrap break-words text-sm leading-7 text-foreground [overflow-wrap:anywhere] sm:text-[15px]">
                {point}
              </p>
            </li>
          ))}
        </ul>
      </section>

      {note.definitions.length > 0 ? (
        <section
          aria-labelledby="note-definitions-heading"
          className="space-y-3"
        >
          <h4
            id="note-definitions-heading"
            className="flex items-center gap-2 text-sm font-semibold text-foreground"
          >
            <Lightbulb className="size-4 text-secondary-foreground" aria-hidden="true" />
            Definitions
          </h4>
          <dl
            aria-label="Definitions"
            className="grid gap-3 sm:grid-cols-2"
          >
            {note.definitions.map((definition, index) => (
              <div
                key={`${index}-${definition.term}`}
                className="min-w-0 rounded-xl border border-border/60 bg-card/70 p-4"
              >
                <dt className="break-words text-sm font-semibold text-foreground [overflow-wrap:anywhere]">
                  {definition.term}
                </dt>
                <dd className="mt-1.5 whitespace-pre-wrap break-words text-sm leading-7 text-muted-foreground [overflow-wrap:anywhere]">
                  {definition.definition}
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}

      <section aria-labelledby="note-sources-heading" className="space-y-3">
        <h4
          id="note-sources-heading"
          className="flex items-center gap-2 text-sm font-semibold text-foreground"
        >
          <Clock3 className="size-4 text-primary" aria-hidden="true" />
          Source references
        </h4>
        {note.source_refs.length > 0 ? (
          <ul aria-label="Source references" className="flex flex-wrap gap-2">
            {note.source_refs.map((source, index) => {
              const timestamp = formatTranscriptSegmentTime(source);
              const matchesTranscript =
                transcript !== undefined &&
                transcript !== null &&
                findMatchingTranscriptSegmentIndex(
                  transcript.segments,
                  source,
                ) >= 0;
              const canNavigate =
                matchesTranscript && onNavigateToSource !== undefined;

              return (
                <li key={`${source.start_seconds}-${source.end_seconds}-${index}`}>
                  {canNavigate ? (
                    <button
                      type="button"
                      onClick={() => onNavigateToSource(source)}
                      className="inline-flex items-center gap-2 rounded-lg border border-primary/25 bg-primary/[0.06] px-3 py-2 text-xs font-medium text-foreground outline-none transition-colors hover:bg-primary/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                    >
                      <Clock3 className="size-3.5 text-primary" aria-hidden="true" />
                      <span className="tabular-nums">{timestamp}</span>
                      <span className="text-muted-foreground">
                        View in transcript
                      </span>
                    </button>
                  ) : (
                    <span className="inline-flex items-center gap-2 rounded-lg border border-border/70 bg-card px-3 py-2 text-xs font-medium text-muted-foreground">
                      <Clock3 className="size-3.5" aria-hidden="true" />
                      <span className="tabular-nums">{timestamp}</span>
                    </span>
                  )}
                  {!matchesTranscript &&
                  transcript !== undefined &&
                  transcript !== null ? (
                    <p className="mt-1 text-[11px] leading-4 text-muted-foreground">
                      No matching transcript segment.
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm leading-6 text-muted-foreground">
            No source references were returned for this note.
          </p>
        )}
      </section>
    </article>
  );
}
