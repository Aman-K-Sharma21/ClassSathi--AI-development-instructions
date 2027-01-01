import { isApiError } from '@/lib/errors';

export const FLASHCARD_PAGE_SIZE = 10;
export const FLASHCARD_LIST_STALE_TIME_MS = 30_000;
export const FLASHCARD_DETAIL_STALE_TIME_MS = 60_000;
export const FLASHCARD_PROGRESS_STALE_TIME_MS = 30_000;

export const FLASHCARD_RATINGS = ['again', 'hard', 'good', 'easy'] as const;

export function getFlashcardGenerationError(error: unknown): string {
  if (!isApiError(error)) {
    return 'Flashcard generation failed. Please try again.';
  }
  if (error.status === 409) return 'The lecture transcript is not ready for flashcard generation.';
  if (error.status === 422) return 'The request could not be accepted. Check the count and try again.';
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
  if (error.status === 502) return 'The AI provider returned invalid flashcard content.';
  if (error.status === 503) return 'The AI provider is temporarily unavailable.';
  if (error.status === 504) return 'The AI provider timed out. Please try again.';
  if (error.status === 404) return 'This lecture was not found.';
  return error.message || 'Flashcard generation failed.';
}

export function getFlashcardListError(error: unknown): string {
  if (!isApiError(error)) return 'Could not load flashcards. Please try again.';
  if (error.status === 404) return 'Flashcards are not available.';
  if (error.status === 401) return 'Your session could not be verified.';
  return error.message || 'Could not load flashcards.';
}

export function getFlashcardDetailError(error: unknown): string {
  if (!isApiError(error)) return 'Could not load this flashcard. Please try again.';
  if (error.status === 404) return 'This flashcard was not found.';
  if (error.status === 401) return 'Your session could not be verified.';
  return error.message || 'Could not load this flashcard.';
}

export function getFlashcardReviewError(error: unknown): string {
  if (!isApiError(error)) return 'The review could not be submitted. Please try again.';
  if (error.status === 409) return 'This idempotency key was already used with a different review.';
  if (error.status === 422) return 'The review request could not be accepted.';
  if (error.status === 404) return 'This flashcard was not found.';
  return error.message || 'The review could not be submitted.';
}