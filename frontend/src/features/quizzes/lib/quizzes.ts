import { isApiError } from '@/lib/errors';

export const QUIZZES_PAGE_SIZE = 10;
export const QUIZ_ATTEMPTS_PAGE_SIZE = 10;
export const QUIZ_LIST_STALE_TIME_MS = 30_000;
export const QUIZ_DETAIL_STALE_TIME_MS = 5 * 60_000;
export const QUIZ_ATTEMPT_STALE_TIME_MS = 30_000;

export interface QuizErrorMessage {
  message: string;
  requestId: string | null;
}

export function getQuizGenerationError(error: unknown): QuizErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'The quiz could not be generated. Please try again.',
      requestId: null,
    };
  }

  const requestId = error.requestId;

  if (error.code === 'source_not_ready') {
    return {
      message:
        'A ready lecture transcript is required before a quiz can be generated.',
      requestId,
    };
  }

  if (error.code === 'validation_error' || error.status === 422) {
    return {
      message: 'The quiz request could not be accepted. Check the options and try again.',
      requestId,
    };
  }

  if (error.code === 'ai_usage_unavailable') {
    return {
      message:
        'AI usage accounting is temporarily unavailable. The quiz was not generated. Please try again shortly.',
      requestId,
    };
  }

  if (error.code === 'ai_usage_limit_exceeded') {
    return {
      message:
        error.message?.trim() ||
        'The AI usage limit was reached. The quiz was not generated. Please try again later.',
      requestId,
    };
  }

  if (error.code === 'rate_limited' || error.status === 429) {
    return {
      message: 'The AI service is rate limited right now. Please wait and try again.',
      requestId,
    };
  }

  if (error.status === 502 || error.code === 'provider_invalid_response') {
    return {
      message: 'The AI provider returned an invalid response. No quiz was created.',
      requestId,
    };
  }

  if (error.status === 503 || error.code === 'provider_unavailable') {
    return {
      message: 'The AI provider is temporarily unavailable. Please try again later.',
      requestId,
    };
  }

  if (error.status === 504 || error.code === 'provider_timeout') {
    return {
      message: 'The AI provider timed out. Please try again.',
      requestId,
    };
  }

  if (error.status === 404) {
    return {
      message: 'This lecture was not found or is no longer available.',
      requestId,
    };
  }

  if (error.status === 401) {
    return {
      message: 'Your session could not be verified. Sign in again and retry.',
      requestId,
    };
  }

  return {
    message: error.message || 'The quiz could not be generated. Please try again.',
    requestId,
  };
}

export function getQuizListError(error: unknown): QuizErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'Could not load quizzes. Please try again.',
      requestId: null,
    };
  }

  if (error.status === 404) {
    return {
      message: 'The requested lecture or quiz was not found.',
      requestId: error.requestId,
    };
  }

  return {
    message: error.message || 'Could not load quizzes. Please try again.',
    requestId: error.requestId,
  };
}

export function getQuizDetailError(error: unknown): QuizErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'Could not load this quiz. Please try again.',
      requestId: null,
    };
  }

  if (error.status === 404) {
    return {
      message: 'This quiz was not found or is no longer available.',
      requestId: error.requestId,
    };
  }

  return {
    message: error.message || 'Could not load this quiz. Please try again.',
    requestId: error.requestId,
  };
}

export function getQuizAttemptError(error: unknown): QuizErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'Could not load this attempt. Please try again.',
      requestId: null,
    };
  }

  if (error.status === 404) {
    return {
      message: 'This quiz attempt was not found.',
      requestId: error.requestId,
    };
  }

  if (error.status === 409) {
    return {
      message: 'This quiz attempt is already submitted.',
      requestId: error.requestId,
    };
  }

  return {
    message: error.message || 'Could not load this attempt. Please try again.',
    requestId: error.requestId,
  };
}

export function getQuizSubmissionError(error: unknown): QuizErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'The quiz could not be submitted. Your answers are preserved.',
      requestId: null,
    };
  }

  if (error.status === 409) {
    return {
      message: 'This attempt has already been submitted.',
      requestId: error.requestId,
    };
  }

  if (error.status === 422) {
    return {
      message: 'The submitted answers were not accepted. Check and try again.',
      requestId: error.requestId,
    };
  }

  return {
    message: error.message || 'The quiz could not be submitted. Your answers are preserved.',
    requestId: error.requestId,
  };
}