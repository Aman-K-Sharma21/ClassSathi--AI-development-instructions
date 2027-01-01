import { isApiError } from '@/lib/errors';

export const TUTOR_PAGE_SIZE = 20;
export const TUTOR_MESSAGE_MAX_LENGTH = 2000;
export const TUTOR_CONVERSATION_STALE_TIME_MS = 60_000;
export const TUTOR_MESSAGE_STALE_TIME_MS = 30_000;

export function getTutorErrorMessage(error: unknown): string {
  if (!isApiError(error)) {
    return 'The tutor request failed. Please try again.';
  }
  if (error.code === 'ai_usage_unavailable') {
    return 'AI usage accounting is temporarily unavailable. Please try again shortly.';
  }
  if (error.code === 'ai_usage_limit_exceeded') {
    return (
      error.message?.trim() ||
      'The AI usage limit was reached. Please try again later.'
    );
  }
  if (error.status === 429) return 'The AI provider is rate limited. Wait a moment and try again.';
  if (error.status === 502) return 'The AI provider returned an invalid response.';
  if (error.status === 503) return 'The AI provider is temporarily unavailable.';
  if (error.status === 504) return 'The AI provider timed out. Please try again.';
  if (error.status === 404) return 'This conversation or lecture was not found.';
  if (error.status === 422) return 'The question could not be accepted. Check its length and try again.';
  return error.message || 'The tutor request failed.';
}

export function hasRelevantContextLabel(value: boolean): string {
  return value
    ? 'Answered using relevant lecture context.'
    : 'No relevant lecture context was found.';
}