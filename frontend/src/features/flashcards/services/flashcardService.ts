import { apiClient } from '@/services/apiClient';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  FlashcardGenerateResponse,
  FlashcardListData,
  FlashcardProgressSummary,
  FlashcardResponse,
  FlashcardReviewHistoryData,
  FlashcardReviewRequest,
  FlashcardReviewResponse,
} from '../types';

export async function generateFlashcards(
  lectureId: string,
  count: number = 10,
  signal?: AbortSignal,
): Promise<FlashcardResponse[]> {
  const response = await apiClient.post<ApiSuccessResponse<FlashcardGenerateResponse['data']>>(
    `/lectures/${encodeURIComponent(lectureId)}/flashcards/generate`,
    { count },
    { signal },
  );
  return response.data.items;
}

export async function listFlashcards(
  params: {
    lectureId?: string;
    dueBefore?: string;
    limit?: number;
    offset?: number;
  } = {},
  signal?: AbortSignal,
): Promise<FlashcardListData> {
  const query: Record<string, import('@/services/apiClient').QueryValue> = {};
  if (params.lectureId) query.lecture_id = params.lectureId;
  if (params.dueBefore) query.due_before = params.dueBefore;
  if (params.limit) query.limit = params.limit;
  if (params.offset) query.offset = params.offset;

  const response = await apiClient.get<ApiSuccessResponse<FlashcardListData>>(
    '/flashcards',
    { query, signal },
  );
  return response.data;
}

export async function getFlashcard(
  flashcardId: string,
  signal?: AbortSignal,
): Promise<FlashcardResponse> {
  const response = await apiClient.get<ApiSuccessResponse<FlashcardResponse>>(
    `/flashcards/${encodeURIComponent(flashcardId)}`,
    { signal },
  );
  return response.data;
}

export async function getProgressSummary(
  signal?: AbortSignal,
): Promise<FlashcardProgressSummary> {
  const response = await apiClient.get<ApiSuccessResponse<FlashcardProgressSummary>>(
    '/flashcards/progress/summary',
    { signal },
  );
  return response.data;
}

export async function listReviews(
  flashcardId: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
): Promise<FlashcardReviewHistoryData> {
  const query: Record<string, import('@/services/apiClient').QueryValue> = {};
  if (params.limit) query.limit = params.limit;
  if (params.offset) query.offset = params.offset;

  const response = await apiClient.get<ApiSuccessResponse<FlashcardReviewHistoryData>>(
    `/flashcards/${encodeURIComponent(flashcardId)}/reviews`,
    { query, signal },
  );
  return response.data;
}

export async function submitReview(
  flashcardId: string,
  rating: FlashcardReviewRequest['rating'],
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<FlashcardReviewResponse> {
  const response = await apiClient.post<ApiSuccessResponse<FlashcardReviewResponse>>(
    `/flashcards/${encodeURIComponent(flashcardId)}/reviews`,
    { rating },
    {
      headers: { 'Idempotency-Key': idempotencyKey },
      signal,
    },
  );
  return response.data;
}