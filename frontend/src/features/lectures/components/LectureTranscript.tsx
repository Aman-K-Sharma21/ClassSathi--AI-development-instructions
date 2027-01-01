import {
  Check,
  CheckCircle2,
  CircleAlert,
  Clock3,
  Copy,
  FileText,
  Loader2,
  RefreshCw,
  Search,
  X,
} from 'lucide-react';
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { isApiError } from '@/lib/errors';
import { formatDateTime } from '@/lib/formatters';
import { cn } from '@/lib/utils';
import {
  useLectureProcessingQuery,
} from '../hooks/useLectureProcessing';
import { useLectureTranscriptQuery } from '../hooks/useLectureTranscript';
import {
  PROCESSING_STATUS_META,
  getProcessingStageLabel,
  getProcessingStatusMessage,
} from '../lib/processing';
import {
  buildTranscriptCopyText,
  countTranscriptMatches,
  countTranscriptMatchesInSegments,
  findMatchingTranscriptSegmentIndex,
  formatTranscriptSegmentTime,
  getTranscriptLanguageLabel,
  isTranscriptTextEmpty,
} from '../lib/transcript';
import type { Lecture } from '../types';
import { HighlightedText } from './HighlightedText';

export interface TranscriptFocusRequest {
  start_seconds: number;
  end_seconds: number;
  requestId: number;
}

interface LectureTranscriptProps {
  lecture: Lecture;
  subjectName: string;
  focusSource?: TranscriptFocusRequest | null;
}

interface TranscriptNoticeProps {
  tone: 'neutral' | 'active' | 'failed';
  title: string;
  children: ReactNode;
  action?: ReactNode;
}

function TranscriptNotice({
  tone,
  title,
  children,
  action,
}: TranscriptNoticeProps) {
  const iconClass =
    tone === 'failed'
      ? 'border-destructive/25 bg-destructive/10 text-destructive'
      : tone === 'active'
        ? 'border-primary/25 bg-primary/10 text-primary'
        : 'border-border bg-muted/50 text-muted-foreground';

  return (
    <div
      role={tone === 'failed' ? 'alert' : 'status'}
      className="rounded-2xl border border-border/75 bg-muted/20 p-4 sm:p-5"
    >
      <div className="flex items-start gap-3.5">
        <span
          className={`flex size-10 shrink-0 items-center justify-center rounded-xl border ${iconClass}`}
        >
          {tone === 'failed' ? (
            <CircleAlert className="size-5" aria-hidden="true" />
          ) : tone === 'active' ? (
            <Loader2
              className="size-5 animate-spin motion-reduce:animate-none"
              aria-hidden="true"
            />
          ) : (
            <FileText className="size-5" aria-hidden="true" />
          )}
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          <div className="mt-1 space-y-1 text-sm leading-6 text-muted-foreground">
            {children}
          </div>
          {action ? <div className="mt-3">{action}</div> : null}
        </div>
      </div>
    </div>
  );
}

function TranscriptLoading() {
  return (
    <div
      role="status"
      aria-label="Loading transcript"
      className="space-y-4"
    >
      <span className="sr-only">Loading transcript…</span>
      <div className="flex flex-wrap gap-2">
        <Skeleton className="h-6 w-32 rounded-full" />
        <Skeleton className="h-6 w-44 rounded-full" />
      </div>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="w-full max-w-md space-y-2">
          <Skeleton className="h-3 w-28" />
          <Skeleton className="h-10 w-full rounded-lg" />
        </div>
        <Skeleton className="h-10 w-40 rounded-lg" />
      </div>
      <div className="space-y-3 rounded-2xl border border-border/70 p-4 sm:p-5">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-4/5" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-3/5" />
      </div>
    </div>
  );
}

export function LectureTranscript({
  lecture,
  subjectName,
  focusSource = null,
}: LectureTranscriptProps) {
  const processingQuery = useLectureProcessingQuery({
    lectureId: lecture.id,
    subjectId: lecture.subject_id,
    hasUploadedAudio: lecture.processing_status !== 'awaiting_upload',
  });
  const processing = processingQuery.data;
  const status = processing?.processing_status ?? lecture.processing_status;
  const stage = processing?.processing_stage ?? null;
  const isReady = status === 'ready';
  const isFailed = status === 'failed';
  // A saved transcript stays readable when a later stage, such as notes
  // generation, fails for the same processing version.
  const transcriptQuery = useLectureTranscriptQuery({
    lectureId: lecture.id,
    enabled: isReady || isFailed,
  });
  const transcript = transcriptQuery.data;

  const [searchQuery, setSearchQuery] = useState('');
  const [copyState, setCopyState] = useState<
    'idle' | 'copying' | 'copied' | 'error'
  >('idle');
  const [focusedSegmentIndex, setFocusedSegmentIndex] = useState<
    number | null
  >(null);
  const segmentRefs = useRef<Array<HTMLLIElement | null>>([]);
  const copyResetTimerRef = useRef<number | null>(null);
  const refreshedIncompleteErrorRef = useRef<unknown>(null);
  const transcriptId = transcript?.id;
  const transcriptError = transcriptQuery.error;

  useEffect(() => {
    setSearchQuery('');
    setCopyState('idle');
    setFocusedSegmentIndex(null);
  }, [transcriptId]);

  // A note source reference can move the reader to the matching transcript
  // segment. No match leaves the transcript unchanged.
  useEffect(() => {
    if (!focusSource) {
      return;
    }

    if (!transcript || transcript.segments.length === 0) {
      setFocusedSegmentIndex(null);
      return;
    }

    const index = findMatchingTranscriptSegmentIndex(
      transcript.segments,
      focusSource,
    );

    if (index < 0) {
      setFocusedSegmentIndex(null);
      return;
    }

    setFocusedSegmentIndex(index);
    const element = segmentRefs.current[index];

    if (element) {
      if (typeof element.scrollIntoView === 'function') {
        element.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
      element.focus({ preventScroll: true });
    }
  }, [focusSource, transcript]);

  // A 409 means the transcript is not ready. Refresh the real processing
  // status once after any in-flight status request settles, and never retry
  // the transcript in a loop.
  useEffect(() => {
    if (
      !transcriptError ||
      !isApiError(transcriptError) ||
      transcriptError.code !== 'processing_not_complete' ||
      processingQuery.isFetching ||
      refreshedIncompleteErrorRef.current === transcriptError
    ) {
      return;
    }

    refreshedIncompleteErrorRef.current = transcriptError;
    void processingQuery.refetch();
  }, [processingQuery.isFetching, processingQuery.refetch, transcriptError]);

  useEffect(() => {
    return () => {
      if (copyResetTimerRef.current !== null) {
        window.clearTimeout(copyResetTimerRef.current);
      }
    };
  }, []);

  const normalizedQuery = searchQuery.trim();
  const hasSegments = Boolean(transcript && transcript.segments.length > 0);
  const hasText = Boolean(transcript && !isTranscriptTextEmpty(transcript));

  const matchCount = useMemo(() => {
    if (!transcript || !normalizedQuery) {
      return 0;
    }

    return hasSegments
      ? countTranscriptMatchesInSegments(transcript.segments, normalizedQuery)
      : countTranscriptMatches(transcript.text, normalizedQuery);
  }, [hasSegments, normalizedQuery, transcript]);

  async function handleCopyTranscript() {
    if (!transcript || !hasText || copyState === 'copying') {
      return;
    }

    setCopyState('copying');

    try {
      if (
        typeof navigator === 'undefined' ||
        !navigator.clipboard ||
        typeof navigator.clipboard.writeText !== 'function'
      ) {
        throw new Error('Clipboard API is unavailable.');
      }

      await navigator.clipboard.writeText(buildTranscriptCopyText(transcript));
      setCopyState('copied');

      if (copyResetTimerRef.current !== null) {
        window.clearTimeout(copyResetTimerRef.current);
      }
      copyResetTimerRef.current = window.setTimeout(() => {
        setCopyState('idle');
      }, 3_000);
    } catch {
      setCopyState('error');
    }
  }

  async function handleCheckAgain() {
    const processingResult = await processingQuery.refetch();
    const refreshedStatus =
      processingResult.data?.processing_status ?? status;

    if (refreshedStatus === 'ready') {
      await transcriptQuery.refetch();
    }
  }

  function renderReadyContent() {
    if (transcriptQuery.isPending) {
      return <TranscriptLoading />;
    }

    if (transcriptQuery.isError) {
      const error = transcriptQuery.error;
      const isNotComplete =
        isApiError(error) && error.code === 'processing_not_complete';
      const isNotFound = isApiError(error) && error.status === 404;
      const requestId = isApiError(error) ? error.requestId : null;
      const isChecking =
        processingQuery.isFetching || transcriptQuery.isFetching;

      if (isNotComplete) {
        return (
          <TranscriptNotice
            tone="active"
            title="Transcript is not ready yet"
            action={
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  void handleCheckAgain();
                }}
                disabled={isChecking}
              >
                {isChecking ? (
                  <Loader2
                    className="animate-spin motion-reduce:animate-none"
                    aria-hidden="true"
                  />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                {isChecking ? 'Checking…' : 'Check again'}
              </Button>
            }
          >
            <p>
              The server reports that processing is not complete. The real
              processing status is being refreshed.
            </p>
            <p>
              The transcript will load automatically when processing is
              ready.
            </p>
          </TranscriptNotice>
        );
      }

      if (isNotFound) {
        return (
          <TranscriptNotice
            tone="neutral"
            title="No transcript is available for this lecture"
            action={
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  void handleCheckAgain();
                }}
                disabled={isChecking}
              >
                {isChecking ? (
                  <Loader2
                    className="animate-spin motion-reduce:animate-none"
                    aria-hidden="true"
                  />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                {isChecking ? 'Checking…' : 'Check again'}
              </Button>
            }
          >
            <p>
              The server has no saved transcript for this recording yet.
            </p>
          </TranscriptNotice>
        );
      }

      return (
        <div className="space-y-3">
          <FormAlert tone="error">
            <p>
              {isApiError(error) && error.message
                ? error.message
                : 'Could not load the transcript. Please try again.'}
            </p>
            {requestId ? (
              <p className="mt-1 text-xs opacity-80">
                Request ID: {requestId}
              </p>
            ) : null}
          </FormAlert>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void transcriptQuery.refetch();
            }}
            disabled={transcriptQuery.isFetching}
          >
            {transcriptQuery.isFetching ? (
              <Loader2
                className="animate-spin motion-reduce:animate-none"
                aria-hidden="true"
              />
            ) : (
              <RefreshCw aria-hidden="true" />
            )}
            {transcriptQuery.isFetching ? 'Trying again…' : 'Try again'}
          </Button>
        </div>
      );
    }

    if (!transcript) {
      return null;
    }

    if (!hasText) {
      return (
        <TranscriptNotice
          tone="neutral"
          title="Transcript is empty"
          action={
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                void transcriptQuery.refetch();
              }}
              disabled={transcriptQuery.isFetching}
            >
              {transcriptQuery.isFetching ? (
                <Loader2
                  className="animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              {transcriptQuery.isFetching
                ? 'Refreshing…'
                : 'Refresh transcript'}
            </Button>
          }
        >
          <p>
            The server returned a transcript without readable text. No
            transcript content is shown.
          </p>
        </TranscriptNotice>
      );
    }

    return (
      <div className="space-y-5">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border/70 pb-4 text-xs text-muted-foreground">
          <Badge
            variant="outline"
            className="border-secondary bg-secondary/45 px-2.5 py-1 text-secondary-foreground"
          >
            Language: {getTranscriptLanguageLabel(transcript.language)}
          </Badge>
          <span className="inline-flex items-center gap-1.5">
            <Clock3 className="size-3.5" aria-hidden="true" />
            Saved {formatDateTime(transcript.created_at)}
          </span>
        </div>

        <div className="space-y-3">
          <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
            <div className="min-w-0 flex-1 space-y-1.5">
              <Label htmlFor="transcript-search">Search transcript</Label>
              <div className="relative max-w-xl">
                <Search
                  className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
                  aria-hidden="true"
                />
                <Input
                  id="transcript-search"
                  type="search"
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  placeholder="Search words or phrases"
                  autoComplete="off"
                  className="pl-9 pr-10"
                  aria-describedby="transcript-search-status"
                />
                {searchQuery ? (
                  <button
                    type="button"
                    onClick={() => setSearchQuery('')}
                    aria-label="Clear transcript search"
                    className="absolute right-2 top-1/2 inline-flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <X className="size-4" aria-hidden="true" />
                  </button>
                ) : null}
              </div>
            </div>

            <Button
              type="button"
              variant="outline"
              onClick={() => {
                void handleCopyTranscript();
              }}
              disabled={copyState === 'copying'}
              className="w-full md:w-auto"
            >
              {copyState === 'copying' ? (
                <Loader2
                  className="animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
              ) : copyState === 'copied' ? (
                <Check aria-hidden="true" />
              ) : (
                <Copy aria-hidden="true" />
              )}
              {copyState === 'copying'
                ? 'Copying…'
                : copyState === 'copied'
                  ? 'Copied'
                  : 'Copy transcript'}
            </Button>
          </div>

          <p
            id="transcript-search-status"
            role="status"
            aria-live="polite"
            className="text-xs leading-5 text-muted-foreground"
          >
            {normalizedQuery
              ? matchCount === 0
                ? `No matches found for “${normalizedQuery}”.`
                : `${matchCount} ${matchCount === 1 ? 'match' : 'matches'} found.`
              : 'Search is case-insensitive and does not change the original transcript.'}
          </p>

          {copyState === 'copied' ? (
            <FormAlert tone="info">
              Transcript copied to clipboard.
            </FormAlert>
          ) : null}
          {copyState === 'error' ? (
            <FormAlert tone="error">
              Could not copy the transcript. Check your browser clipboard
              permission and try again.
            </FormAlert>
          ) : null}
        </div>

        {hasSegments ? (
          <div className="space-y-4">
            <div className="rounded-2xl border border-border/70 bg-card p-4 sm:p-5">
              <h3 className="mb-2 text-sm font-semibold text-foreground">
                Full transcript
              </h3>
              <p className="min-w-0 whitespace-pre-wrap break-words text-[15px] leading-7 text-foreground [overflow-wrap:anywhere]">
                <HighlightedText
                  text={transcript.text}
                  query=""
                />
              </p>
            </div>
            <ol
              aria-label="Transcript segments"
              className="space-y-3"
            >
            {transcript.segments.map((segment, index) => {
              const isFocused = focusedSegmentIndex === index;
              return (
              <li
                key={`${segment.start_seconds}-${segment.end_seconds}-${index}`}
                ref={(element) => {
                  segmentRefs.current[index] = element;
                }}
                tabIndex={-1}
                aria-current={isFocused ? 'true' : undefined}
                className={cn(
                  'grid min-w-0 gap-2 rounded-2xl border border-border/70 bg-muted/20 p-4 transition-colors outline-none sm:grid-cols-[auto_minmax(0,1fr)] sm:gap-4 sm:p-5',
                  isFocused &&
                    'border-primary/50 bg-primary/[0.04] ring-2 ring-primary/35',
                )}
              >
                {isFocused ? (
                  <span className="sr-only">Selected source reference.</span>
                ) : null}
                <div className="flex items-center gap-1.5 self-start rounded-lg border border-border/70 bg-card px-2 py-1 text-xs font-medium tabular-nums text-muted-foreground">
                  <Clock3 className="size-3.5" aria-hidden="true" />
                  <span>{formatTranscriptSegmentTime(segment)}</span>
                </div>
                <p className="min-w-0 whitespace-pre-wrap break-words text-[15px] leading-7 text-foreground [overflow-wrap:anywhere]">
                  <HighlightedText
                    text={segment.text}
                    query={normalizedQuery}
                  />
                </p>
              </li>
              );
            })}
            </ol>
          </div>
        ) : (
          <div className="rounded-2xl border border-border/70 bg-muted/15 p-4 sm:p-6">
            <p className="min-w-0 whitespace-pre-wrap break-words text-[15px] leading-7 text-foreground [overflow-wrap:anywhere] sm:text-base sm:leading-8">
              <HighlightedText
                text={transcript.text}
                query={normalizedQuery}
              />
            </p>
          </div>
        )}
      </div>
    );
  }

  function renderFailedContent() {
    if (transcriptQuery.isPending) {
      return <TranscriptLoading />;
    }

    const unavailable = (
      <TranscriptNotice tone="failed" title="Transcript unavailable">
        <p>
          Processing failed for this recording before a transcript could be
          saved. The Lecture processing section above shows the failure
          details and retry action.
        </p>
      </TranscriptNotice>
    );

    if (transcriptQuery.isError) {
      const error = transcriptQuery.error;
      const isNotFound = isApiError(error) && error.status === 404;
      return isNotFound ? unavailable : renderReadyContent();
    }

    if (!transcript) {
      return unavailable;
    }

    if (!hasText) {
      return renderReadyContent();
    }

    return (
      <div className="space-y-5">
        <TranscriptNotice
          tone="neutral"
          title="Transcript saved; notes generation failed"
        >
          <p>
            Transcription succeeded and your transcript is saved. Notes
            generation failed, so notes are not available for this lecture
            yet.
          </p>
          <p>
            You can still read and copy the transcript below. Use Lecture
            processing to retry notes; the saved transcript will be reused.
          </p>
        </TranscriptNotice>
        {renderReadyContent()}
      </div>
    );
  }

  return (
    <section
      id="lecture-transcript-section"
      aria-labelledby="lecture-transcript-heading"
      className="scroll-mt-24 overflow-hidden rounded-2xl border border-border/80 bg-card shadow-card"
    >
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-3.5">
            <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/15">
              <FileText className="size-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2
                id="lecture-transcript-heading"
                className="text-lg font-semibold tracking-[-0.015em] text-foreground"
              >
                Transcript
              </h2>
              <p className="mt-1 break-words text-sm leading-6 text-muted-foreground [overflow-wrap:anywhere]">
                {lecture.title} · {subjectName}
              </p>
            </div>
          </div>

          {isReady && transcript && hasText ? (
            <Badge
              variant="outline"
              className="border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-emerald-800 dark:border-emerald-400/25 dark:text-emerald-200"
            >
              <CheckCircle2 aria-hidden="true" />
              Available
            </Badge>
          ) : null}
          {isFailed && transcript && hasText ? (
            <Badge
              variant="outline"
              className="border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-amber-900 dark:border-amber-400/25 dark:text-amber-100"
            >
              <FileText aria-hidden="true" />
              Saved transcript
            </Badge>
          ) : null}
        </div>
      </div>

      <div className="p-5 sm:p-6">
        {!isReady ? (
          status === 'awaiting_upload' ? (
            <TranscriptNotice tone="neutral" title="No transcript yet">
              <p>
                Upload a recording in the Lecture audio section. The
                transcript will appear here after processing is ready.
              </p>
            </TranscriptNotice>
          ) : status === 'failed' ? (
            renderFailedContent()
          ) : (
            <TranscriptNotice
              tone="active"
              title="Transcript is not available yet"
            >
              <p>
                Current processing state: {PROCESSING_STATUS_META[status].label}
                {' · '}
                {getProcessingStageLabel(stage, status)}.
              </p>
              <p>{getProcessingStatusMessage(status, stage)}</p>
              <p>
                The transcript will load automatically when processing is
                ready.
              </p>
            </TranscriptNotice>
          )
        ) : (
          renderReadyContent()
        )}
      </div>
    </section>
  );
}
