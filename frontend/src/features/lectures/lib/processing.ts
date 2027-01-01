import { isApiError } from '@/lib/errors';
import { isLectureProcessingActive } from './lectureValidation';
import type {
  LectureProcessingError,
  LectureProcessingStatus,
} from '../types';

/** Single source of truth for bounded processing-status polling. */
export const PROCESSING_POLL_TIMING = {
  initialDelayMs: 2_500,
  mediumDelayMs: 6_000,
  maxDelayMs: 12_000,
  mediumAfterPolls: 3,
  maxAfterPolls: 6,
} as const;

export interface ProcessingPollDelayInput {
  status: LectureProcessingStatus | null | undefined;
  successfulPolls: number;
  requestFailed: boolean;
  errorStatus?: number | null;
  tabHidden: boolean;
  hasUploadedAudio: boolean;
}

/**
 * Return the next poll delay in milliseconds, or false to stop polling.
 * Network and server faults never turn into a failed processing state.
 */
export function getProcessingPollDelay({
  status,
  successfulPolls,
  requestFailed,
  errorStatus = null,
  tabHidden,
  hasUploadedAudio,
}: ProcessingPollDelayInput): number | false {
  if (tabHidden) {
    return false;
  }

  if (errorStatus === 401 || errorStatus === 403 || errorStatus === 404) {
    return false;
  }

  if (
    status === 'awaiting_upload' ||
    status === 'ready' ||
    status === 'failed'
  ) {
    return false;
  }

  if (!status) {
    return requestFailed && hasUploadedAudio
      ? PROCESSING_POLL_TIMING.maxDelayMs
      : false;
  }

  if (!isLectureProcessingActive(status)) {
    return false;
  }

  if (requestFailed) {
    return PROCESSING_POLL_TIMING.maxDelayMs;
  }

  if (successfulPolls >= PROCESSING_POLL_TIMING.maxAfterPolls) {
    return PROCESSING_POLL_TIMING.maxDelayMs;
  }

  if (successfulPolls >= PROCESSING_POLL_TIMING.mediumAfterPolls) {
    return PROCESSING_POLL_TIMING.mediumDelayMs;
  }

  return PROCESSING_POLL_TIMING.initialDelayMs;
}

export interface ProcessingStatusMeta {
  label: string;
  message: string;
}

export const PROCESSING_STATUS_META: Record<
  LectureProcessingStatus,
  ProcessingStatusMeta
> = {
  awaiting_upload: {
    label: 'Awaiting upload',
    message: 'Upload a recording to start processing.',
  },
  queued: {
    label: 'Queued',
    message: 'Your recording is waiting to be processed.',
  },
  transcribing: {
    label: 'Transcribing',
    message: 'Converting your lecture audio into text.',
  },
  generating_notes: {
    label: 'Generating notes',
    message: 'Preparing your learning materials.',
  },
  indexing: {
    label: 'Indexing',
    message: 'Organising lecture content for contextual learning.',
  },
  ready: {
    label: 'Ready',
    message: 'Your lecture is ready.',
  },
  failed: {
    label: 'Failed',
    message: 'Processing could not be completed.',
  },
};

const PROCESSING_STAGE_LABELS: Record<string, string> = {
  queued: 'Queued',
  queued_notes: 'Waiting to generate notes',
  queued_notes_no_definitions: 'Waiting to generate notes',
  transcribing: 'Transcribing audio',
  generating_notes: 'Generating notes',
  indexing: 'Indexing lecture content',
  notes_complete: 'Notes complete',
  failed: 'Failed',
};

export function getProcessingStageLabel(
  stage: string | null | undefined,
  status: LectureProcessingStatus,
): string {
  const normalized = stage?.trim();

  if (!normalized) {
    return PROCESSING_STATUS_META[status].label;
  }

  const knownLabel = PROCESSING_STAGE_LABELS[normalized.toLowerCase()];

  if (knownLabel) {
    return knownLabel;
  }

  const readable = normalized.replace(/[_-]+/g, ' ').toLowerCase();
  return readable.charAt(0).toUpperCase() + readable.slice(1);
}

export function getProcessingStatusMessage(
  status: LectureProcessingStatus,
  stage: string | null | undefined,
): string {
  const normalizedStage = stage?.trim().toLowerCase() ?? '';

  if (
    status === 'queued' &&
    (normalizedStage === 'queued_notes' ||
      normalizedStage === 'queued_notes_no_definitions')
  ) {
    return 'Your transcript is saved and notes generation is waiting to be processed.';
  }

  return PROCESSING_STATUS_META[status].message;
}

export type ProcessingTimelineStepState =
  | 'complete'
  | 'current'
  | 'failed';

export interface ProcessingTimelineStep {
  id: string;
  label: string;
  state: ProcessingTimelineStepState;
}

const PIPELINE_STEPS = [
  { id: 'queued', label: 'Queued' },
  { id: 'transcribing', label: 'Transcribing' },
  { id: 'generating_notes', label: 'Generating notes' },
] as const;

/**
 * Build only the steps that the backend state confirms were reached.
 * Future stages and percentages are never shown.
 */
export function getProcessingTimeline(
  status: LectureProcessingStatus,
  stage: string | null | undefined,
): ProcessingTimelineStep[] {
  if (status === 'awaiting_upload') {
    return [];
  }

  if (status === 'failed') {
    return [
      {
        id: 'failed',
        label: getProcessingStageLabel(stage, status),
        state: 'failed',
      },
    ];
  }

  if (status === 'ready') {
    return [
      ...PIPELINE_STEPS.map((step) => ({
        ...step,
        state: 'complete' as const,
      })),
      { id: 'ready', label: 'Ready', state: 'current' as const },
    ];
  }

  const currentIndex = PIPELINE_STEPS.findIndex(
    (step) => step.id === status,
  );

  if (currentIndex >= 0) {
    const completed = PIPELINE_STEPS.slice(0, currentIndex).map((step) => ({
      ...step,
      state: 'complete' as const,
    }));
    const currentStep = PIPELINE_STEPS[currentIndex]!;

    return [
      ...completed,
      {
        id: currentStep.id,
        label:
          currentStep.id === 'queued'
            ? getProcessingStageLabel(stage, status)
            : currentStep.label,
        state: 'current',
      },
    ];
  }

  return [
    ...PIPELINE_STEPS.map((step) => ({
      ...step,
      state: 'complete' as const,
    })),
    {
      id: status,
      label: getProcessingStageLabel(stage, status),
      state: 'current' as const,
    },
  ];
}

export interface ProcessingErrorMessage {
  message: string;
  requestId: string | null;
}

export function getProcessingRetryError(
  error: unknown,
): ProcessingErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'The retry request failed. Check the processing status before you try again.',
      requestId: null,
    };
  }

  const requestId = error.requestId;

  switch (error.code) {
    case 'processing_not_retryable':
      return {
        message:
          'This lecture cannot be retried yet. Processing may still be active, the retry cooldown may not have ended, or the server may not allow a retry for this failure. Refresh the status before you try again.',
        requestId,
      };
    case 'not_found':
      return {
        message: 'This lecture was not found or is no longer available.',
        requestId,
      };
    case 'validation_error':
      return {
        message:
          'The server could not accept this retry request. Check the lecture status before you try again.',
        requestId,
      };
    case 'storage_unavailable':
      return {
        message:
          'Lecture audio storage is temporarily unavailable. A retry was not started. Please try again later.',
        requestId,
      };
    case 'network_error':
      return {
        message:
          'The retry request was interrupted before the server confirmed it. Check the processing status before you try again.',
        requestId,
      };
    case 'authentication_required':
    case 'invalid_token':
      return {
        message:
          'Your session could not be verified. Sign in again, then try the retry.',
        requestId,
      };
    case 'auth_unavailable':
      return {
        message:
          'ClassSathi could not verify your session right now. A retry was not started. Please try again.',
        requestId,
      };
    case 'internal_error':
      return {
        message: 'The server could not start a retry. Please try again.',
        requestId,
      };
    default:
      return {
        message:
          error.message ||
          'The retry request failed. Check the processing status before you try again.',
        requestId,
      };
  }
}

export function getProcessingLoadError(error: unknown): string {
  if (isApiError(error)) {
    if (error.status === 404) {
      return 'Processing status is not available for this lecture.';
    }
    if (error.status === 401) {
      return 'Your session could not be verified while checking processing status.';
    }
  }

  return 'Could not check the latest processing status. The last known state is shown, and ClassSathi will try again automatically.';
}

export function isTerminalProcessingStatus(
  status: LectureProcessingStatus,
): boolean {
  return status === 'ready' || status === 'failed' || status === 'awaiting_upload';
}

export function getProcessingErrorMessage(
  error: LectureProcessingError | null | undefined,
): string | null {
  const message = error?.message?.trim();
  return message || null;
}
