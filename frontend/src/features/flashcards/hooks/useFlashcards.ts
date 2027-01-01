import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import type {
  FlashcardListData,
  FlashcardProgressSummary,
  FlashcardReviewHistoryData,
  FlashcardReviewRating,
  FlashcardReviewResponse,
} from '../types';
import {
  generateFlashcards,
  getFlashcard,
  getProgressSummary,
  listFlashcards,
  listReviews,
  submitReview,
} from '../services/flashcardService';

export const flashcardKeys = {
  all: ['flashcards'] as const,
  list: (params: Record<string, unknown>) => [...flashcardKeys.all, 'list', params] as const,
  detail: (id: string) => [...flashcardKeys.all, 'detail', id] as const,
  progress: () => [...flashcardKeys.all, 'progress'] as const,
  reviews: (id: string, params: Record<string, unknown>) => [...flashcardKeys.all, 'reviews', id, params] as const,
};

export function useFlashcardListQuery(params: {
  lectureId?: string;
  dueBefore?: string;
  limit?: number;
  offset?: number;
  enabled?: boolean;
}) {
  const { enabled = true, ...rest } = params;
  return useQuery<FlashcardListData>({
    queryKey: flashcardKeys.list(rest as Record<string, unknown>),
    queryFn: ({ signal }) => listFlashcards(rest, signal),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

export function useFlashcardDetailQuery(flashcardId: string, enabled = true) {
  return useQuery({
    queryKey: flashcardKeys.detail(flashcardId),
    queryFn: ({ signal }) => getFlashcard(flashcardId, signal),
    enabled: Boolean(flashcardId) && enabled,
    staleTime: 60_000,
  });
}

export function useFlashcardProgressQuery(enabled = true) {
  return useQuery<FlashcardProgressSummary>({
    queryKey: flashcardKeys.progress(),
    queryFn: ({ signal }) => getProgressSummary(signal),
    enabled,
    staleTime: 30_000,
  });
}

export function useFlashcardReviewsQuery(
  flashcardId: string,
  params: { limit?: number; offset?: number } = {},
  enabled = true,
) {
  return useQuery<FlashcardReviewHistoryData>({
    queryKey: flashcardKeys.reviews(flashcardId, params as Record<string, unknown>),
    queryFn: ({ signal }) => listReviews(flashcardId, params, signal),
    enabled: Boolean(flashcardId) && enabled,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

export function useGenerateFlashcardsMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ lectureId, count }: { lectureId: string; count: number }) =>
      generateFlashcards(lectureId, count),
    retry: 0,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: flashcardKeys.all });
    },
  });
}

export function useSubmitReviewMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      flashcardId,
      rating,
      idempotencyKey,
    }: {
      flashcardId: string;
      rating: FlashcardReviewRating;
      idempotencyKey: string;
    }) => submitReview(flashcardId, rating, idempotencyKey),
    retry: 0,
    onSuccess: (result: FlashcardReviewResponse) => {
      void queryClient.invalidateQueries({
        queryKey: flashcardKeys.detail(result.flashcard_id),
      });
      void queryClient.invalidateQueries({ queryKey: flashcardKeys.all });
    },
  });
}