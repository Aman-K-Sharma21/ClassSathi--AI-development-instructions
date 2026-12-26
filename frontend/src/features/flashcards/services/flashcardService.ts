import { env } from '../../../config/env';
import { apiClient } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import { MOCK_FLASHCARDS } from '../mocks/flashcards.mock';
import type {
  FlashcardItem,
  FlashcardRating,
  FlashcardReviewResponse,
} from '../types';

/**
 * Typed Flashcard service matching docs/api-contract.md Section 9.
 * Sends required Idempotency-Key header when submitting reviews.
 */

function makeIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export const flashcardService = {
  async listDue(
    params: PaginationParams & { subject_id?: UUID } = {},
  ): Promise<PaginatedData<FlashcardItem>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      return {
        items: MOCK_FLASHCARDS.slice(offset, offset + limit).map((c) => ({ ...c })),
        pagination: { limit, offset, total: MOCK_FLASHCARDS.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<FlashcardItem>>>(
      '/flashcards/due',
      {
        query: {
          subject_id: params.subject_id,
          limit: params.limit,
          offset: params.offset,
        },
      },
    );
    return res.data;
  },

  async submitReview(
    flashcardId: UUID,
    rating: FlashcardRating,
  ): Promise<FlashcardReviewResponse> {
    if (env.useMockData) {
      return {
        review_id: makeIdempotencyKey(),
        flashcard_id: flashcardId,
        rating,
        reviewed_at: new Date().toISOString(),
        due_at: new Date(Date.now() + 2 * 24 * 60 * 60 * 1000).toISOString(),
        interval_days: 2,
      };
    }

    const res = await apiClient.post<ApiSuccessResponse<FlashcardReviewResponse>>(
      `/flashcards/${flashcardId}/reviews`,
      { rating },
      { headers: { 'Idempotency-Key': makeIdempotencyKey() } },
    );
    return res.data;
  },
};
