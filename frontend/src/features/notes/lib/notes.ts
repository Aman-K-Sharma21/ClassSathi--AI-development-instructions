import { isApiError } from '@/lib/errors';

export const NOTES_PAGE_SIZE = 5;
export const NOTES_LIST_STALE_TIME_MS = 30_000;
export const NOTE_DETAIL_STALE_TIME_MS = 5 * 60_000;

/**
 * The backend returns a relative status URL for the existing processing
 * endpoint. Only this exact path is accepted; the frontend never fetches an
 * arbitrary URL from a response.
 */
export function isExpectedNoteStatusUrl(
  value: string,
  lectureId: string,
): boolean {
  if (!value.startsWith('/') || value.includes('://')) {
    return false;
  }

  return value === `/api/v1/lectures/${lectureId}/processing`;
}

export interface NoteErrorMessage {
  message: string;
  requestId: string | null;
}

export interface NoteGenerationError extends NoteErrorMessage {
  /** True when the request outcome is unknown and a retry may be unsafe. */
  isUncertain: boolean;
}

export function getNoteGenerationError(error: unknown): NoteGenerationError {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'The notes request failed. Your earlier versions are unchanged.',
      requestId: null,
      isUncertain: false,
    };
  }

  const requestId = error.requestId;

  if (error.code === 'transcript_not_ready') {
    return {
      message:
        'A valid transcript is required before notes can be generated. Wait for the transcript to be ready, then try again.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.code === 'processing_in_progress') {
    return {
      message:
        'Lecture processing is already in progress. Wait for it to finish before you generate notes.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.code === 'network_error' || error.status === 0) {
    return {
      message:
        'Could not reach ClassSathi to request notes. The request may not have been sent. Check the lecture processing status before you try again.',
      requestId,
      isUncertain: true,
    };
  }

  if (error.code === 'authentication_required' || error.code === 'invalid_token') {
    return {
      message:
        'Your session could not be verified. Sign in again, then try generating notes.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.code === 'auth_unavailable') {
    return {
      message:
        'ClassSathi could not verify your session right now. Notes were not requested. Please try again.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.code === 'ai_usage_unavailable') {
    return {
      message:
        'AI usage accounting is temporarily unavailable. Notes were not generated. Please try again shortly.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.code === 'ai_usage_limit_exceeded') {
    return {
      message:
        error.message?.trim() ||
        'The AI usage limit was reached. Notes were not generated. Please try again later.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 429 || error.code === 'ai_provider_rate_limited') {
    return {
      message:
        'The AI service is rate limited right now. Notes were not generated. Wait a moment, then try again.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 502) {
    return {
      message:
        'The AI provider returned an invalid response. Notes were not generated. Your earlier versions are unchanged.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 503 || error.code === 'provider_unavailable') {
    return {
      message:
        'The AI provider is temporarily unavailable. Notes were not generated. Your earlier versions are unchanged. Please try again later.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 504 || error.code === 'provider_timeout') {
    return {
      message:
        'The AI provider timed out. Notes were not generated. Your earlier versions are unchanged. Please try again.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 404) {
    return {
      message: 'This lecture was not found or is no longer available.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 422 || error.code === 'validation_error') {
    return {
      message:
        'The server could not accept this notes request. Check the options and try again.',
      requestId,
      isUncertain: false,
    };
  }

  if (error.status === 401) {
    return {
      message: 'Your session could not be verified. Sign in again, then try generating notes.',
      requestId,
      isUncertain: false,
    };
  }

  return {
    message:
      error.message ||
      'The server could not start notes generation. Please try again. Your earlier versions are unchanged.',
    requestId,
    isUncertain: false,
  };
}

export function getNotesListError(error: unknown): NoteErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'Could not load the note versions for this lecture. Please try again.',
      requestId: null,
    };
  }

  if (error.status === 404) {
    return {
      message: 'Notes are not available for this lecture.',
      requestId: error.requestId,
    };
  }

  if (error.status === 401) {
    return {
      message:
        'Your session could not be verified while loading the note versions.',
      requestId: error.requestId,
    };
  }

  return {
    message:
      error.message ||
      'Could not load the note versions for this lecture. Please try again.',
    requestId: error.requestId,
  };
}

export function getNoteDetailError(error: unknown): NoteErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'Could not load this note version. Please try again.',
      requestId: null,
    };
  }

  if (error.status === 404) {
    return {
      message:
        'This note version was not found. It may no longer be available.',
      requestId: error.requestId,
    };
  }

  if (error.status === 401) {
    return {
      message: 'Your session could not be verified while loading this note.',
      requestId: error.requestId,
    };
  }

  return {
    message:
      error.message || 'Could not load this note version. Please try again.',
    requestId: error.requestId,
  };
}
