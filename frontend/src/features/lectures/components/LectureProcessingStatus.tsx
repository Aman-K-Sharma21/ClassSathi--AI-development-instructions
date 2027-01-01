import {
  CheckCircle2,
  CircleAlert,
  CircleDashed,
  Clock3,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { useEffect, useRef } from 'react';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Button } from '@/components/ui/button';
import { isApiError } from '@/lib/errors';
import { formatDateTime } from '@/lib/formatters';
import { cn } from '@/lib/utils';
import {
  useLectureProcessingQuery,
  useRetryLectureProcessingMutation,
} from '../hooks/useLectureProcessing';
import { isLectureProcessingActive } from '../lib/lectureValidation';
import {
  PROCESSING_STATUS_META,
  getProcessingErrorMessage,
  getProcessingLoadError,
  getProcessingRetryError,
  getProcessingStageLabel,
  getProcessingStatusMessage,
  getProcessingTimeline,
  type ProcessingTimelineStep,
} from '../lib/processing';
import type { Lecture, LectureProcessingStatus } from '../types';

interface LectureProcessingStatusProps {
  lecture: Lecture;
}

function timelineIcon(
  step: ProcessingTimelineStep,
  status: LectureProcessingStatus,
) {
  if (step.state === 'failed') {
    return CircleAlert;
  }
  if (step.state === 'complete') {
    return CheckCircle2;
  }
  if (status === 'ready') {
    return CheckCircle2;
  }
  if (isLectureProcessingActive(status)) {
    return Loader2;
  }
  return CircleDashed;
}

function timelineStateLabel(
  step: ProcessingTimelineStep,
  status: LectureProcessingStatus,
): string {
  if (step.state === 'failed') {
    return 'Failed';
  }
  if (step.state === 'complete') {
    return 'Completed';
  }
  if (status === 'ready') {
    return 'Completed';
  }
  return 'In progress';
}

function statusSummaryClass(status: LectureProcessingStatus): string {
  switch (status) {
    case 'ready':
      return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-900 dark:border-emerald-400/25 dark:text-emerald-100';
    case 'failed':
      return 'border-destructive/30 bg-destructive/10 text-destructive';
    case 'awaiting_upload':
      return 'border-border bg-muted/35 text-foreground';
    default:
      return 'border-primary/25 bg-primary/[0.06] text-foreground';
  }
}

export function LectureProcessingStatus({
  lecture,
}: LectureProcessingStatusProps) {
  const processingQuery = useLectureProcessingQuery({
    lectureId: lecture.id,
    subjectId: lecture.subject_id,
    hasUploadedAudio: lecture.processing_status !== 'awaiting_upload',
  });
  const retryMutation = useRetryLectureProcessingMutation();
  const retryInFlightRef = useRef(false);

  useEffect(() => {
    if (retryMutation.isSuccess || retryMutation.isError) {
      retryInFlightRef.current = false;
    }
  }, [retryMutation.isError, retryMutation.isSuccess]);

  const processing = processingQuery.data;
  const status = processing?.processing_status ?? lecture.processing_status;
  const stage = processing?.processing_stage ?? null;
  const attempt = processing?.processing_attempt;
  const updatedAt = processing?.processing_updated_at ?? null;
  const statusMeta = PROCESSING_STATUS_META[status];
  const statusMessage = getProcessingStatusMessage(status, stage);
  const stageLabel = getProcessingStageLabel(stage, status);
  const timeline = getProcessingTimeline(status, stage);
  const isActive = isLectureProcessingActive(status);
  const isFailed = status === 'failed';
  const failureMessage = isFailed
    ? getProcessingErrorMessage(processing?.error)
    : null;
  const loadError = processingQuery.isError ? processingQuery.error : null;
  const loadErrorRequestId =
    loadError && isApiError(loadError) ? loadError.requestId : null;
  const retryError = retryMutation.error
    ? getProcessingRetryError(retryMutation.error)
    : null;
  const retryAccepted =
    retryMutation.isSuccess &&
    retryMutation.data?.processing_status === 'queued' &&
    status === 'queued';
  const retryPending = retryMutation.isPending;

  function handleRetry() {
    if (retryInFlightRef.current || retryPending || !isFailed) {
      return;
    }

    retryInFlightRef.current = true;
    retryMutation.mutate({
      lectureId: lecture.id,
      subjectId: lecture.subject_id,
    });
  }

  return (
    <section
      aria-labelledby="lecture-processing-heading"
      className="overflow-hidden rounded-2xl border border-border/80 bg-card shadow-card"
    >
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3.5">
            <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-secondary/60 text-secondary-foreground ring-1 ring-border/70">
              <Clock3 className="size-5" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <h2
                id="lecture-processing-heading"
                className="text-lg font-semibold tracking-[-0.015em] text-foreground"
              >
                Lecture processing
              </h2>
              <p className="mt-1 text-sm leading-6 text-muted-foreground">
                Follow the real status reported by the ClassSathi server.
              </p>
            </div>
          </div>

          {processingQuery.isFetching && !isActive ? (
            <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
              <Loader2
                className="size-3.5 animate-spin motion-reduce:animate-none"
                aria-hidden="true"
              />
              Checking status…
            </span>
          ) : null}
        </div>
      </div>

      <div className="space-y-5 p-5 sm:p-6">
        <div
          role="status"
          aria-live="polite"
          className={cn(
            'rounded-2xl border p-4 sm:p-5',
            statusSummaryClass(status),
          )}
        >
          <div className="flex items-start gap-3">
            {status === 'ready' ? (
              <CheckCircle2
                className="mt-0.5 size-5 shrink-0"
                aria-hidden="true"
              />
            ) : status === 'failed' ? (
              <CircleAlert
                className="mt-0.5 size-5 shrink-0"
                aria-hidden="true"
              />
            ) : isActive ? (
              <Loader2
                className="mt-0.5 size-5 shrink-0 animate-spin motion-reduce:animate-none"
                aria-hidden="true"
              />
            ) : (
              <Clock3
                className="mt-0.5 size-5 shrink-0"
                aria-hidden="true"
              />
            )}
            <div className="min-w-0">
              <p className="text-sm font-semibold">
                {statusMeta.label}
                {processingQuery.data ? '' : ' (last known state)'}
              </p>
              <p className="mt-1 text-sm leading-6 opacity-85">
                {statusMessage}
              </p>
            </div>
          </div>
        </div>

        {!processingQuery.data && processingQuery.isPending ? (
          <p className="text-xs leading-5 text-muted-foreground">
            Checking the current processing state with the server…
          </p>
        ) : null}

        {loadError ? (
          <FormAlert tone="warning">
            <p>{getProcessingLoadError(loadError)}</p>
            {loadErrorRequestId ? (
              <p className="mt-1 text-xs opacity-80">
                Request ID: {loadErrorRequestId}
              </p>
            ) : null}
          </FormAlert>
        ) : null}

        {timeline.length > 0 ? (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
              Reported progress
            </h3>
            <ol
              aria-label="Processing timeline"
              className="mt-3 space-y-0"
            >
              {timeline.map((step, index) => {
                const Icon = timelineIcon(step, status);
                const isLast = index === timeline.length - 1;
                const isCurrentStep =
                  step.state === 'current' || step.state === 'failed';

                return (
                  <li
                    key={`${step.id}-${index}`}
                    aria-current={isCurrentStep ? 'step' : undefined}
                    className="relative flex gap-3 pb-4 last:pb-0"
                  >
                    {!isLast ? (
                      <span
                        aria-hidden="true"
                        className="absolute left-[13px] top-7 h-[calc(100%-1.5rem)] w-px bg-border"
                      />
                    ) : null}
                    <span
                      className={cn(
                        'relative z-10 flex size-7 shrink-0 items-center justify-center rounded-full border',
                        step.state === 'complete' &&
                          'border-secondary bg-secondary/60 text-secondary-foreground',
                        step.state === 'failed' &&
                          'border-destructive/30 bg-destructive/10 text-destructive',
                        step.state === 'current' &&
                          status === 'ready' &&
                          'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
                        step.state === 'current' &&
                          status !== 'ready' &&
                          'border-primary/30 bg-primary/10 text-primary',
                      )}
                    >
                      <Icon
                        className={cn(
                          'size-4',
                          isCurrentStep &&
                            isActive &&
                            'animate-spin motion-reduce:animate-none',
                        )}
                        aria-hidden="true"
                      />
                    </span>
                    <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-3 gap-y-1 pt-0.5">
                      <span
                        className={cn(
                          'text-sm',
                          isCurrentStep
                            ? 'font-semibold text-foreground'
                            : 'font-medium text-muted-foreground',
                        )}
                      >
                        {step.label}
                      </span>
                      <span
                        className={cn(
                          'text-[11px] font-medium uppercase tracking-[0.08em]',
                          step.state === 'failed'
                            ? 'text-destructive'
                            : step.state === 'complete' || status === 'ready'
                              ? 'text-secondary-foreground'
                              : 'text-primary',
                        )}
                      >
                        {timelineStateLabel(step, status)}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        ) : null}

        <dl className="grid gap-4 border-t border-border/70 pt-5 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-xs text-muted-foreground">Current stage</dt>
            <dd className="mt-1 font-medium text-foreground">
              {stageLabel}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">
              Last updated
            </dt>
            <dd className="mt-1 font-medium text-foreground">
              {updatedAt
                ? formatDateTime(updatedAt)
                : processing
                  ? 'Not reported yet'
                  : 'Waiting for server details'}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">
              Attempt number
            </dt>
            <dd className="mt-1 font-medium text-foreground">
              {attempt !== undefined
                ? `Attempt ${attempt}`
                : 'Waiting for server details'}
            </dd>
          </div>
        </dl>

        {isFailed ? (
          <div className="space-y-3 rounded-2xl border border-destructive/25 bg-destructive/[0.04] p-4 sm:p-5">
            <FormAlert tone="error">
              <p className="font-medium">
                {failureMessage ?? 'Processing could not be completed.'}
              </p>
              <p className="mt-1 text-xs leading-5 opacity-85">
                The server decides whether this failed job is eligible for a
                retry. An active job, cooldown, missing audio, or an uncertain
                provider outcome can make retry unavailable.
              </p>
            </FormAlert>

            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                onClick={handleRetry}
                disabled={retryPending}
              >
                {retryPending ? (
                  <Loader2
                    className="animate-spin motion-reduce:animate-none"
                    aria-hidden="true"
                  />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                {retryPending ? 'Retrying…' : 'Retry processing'}
              </Button>
              {!retryPending ? (
                <p className="text-xs leading-5 text-muted-foreground">
                  The lecture stays failed until the server accepts the retry.
                </p>
              ) : null}
            </div>

            {retryError ? (
              <FormAlert tone="error">
                <p>{retryError.message}</p>
                {retryError.requestId ? (
                  <p className="mt-1 text-xs opacity-80">
                    Request ID: {retryError.requestId}
                  </p>
                ) : null}
              </FormAlert>
            ) : null}

            {retryAccepted ? (
              <FormAlert tone="info">
                Retry accepted. The lecture is queued for another processing
                attempt.
              </FormAlert>
            ) : null}
          </div>
        ) : null}

        {!isFailed && retryAccepted ? (
          <FormAlert tone="info">
            Retry accepted. The lecture is queued for another processing
            attempt.
          </FormAlert>
        ) : null}
      </div>
    </section>
  );
}
