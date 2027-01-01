import type { UUID } from '@/types/api';

export interface FlashcardGenerateRequest {
  count: number;
}

export interface FlashcardGenerateResponse {
  data: {
    items: FlashcardResponse[];
  };
}

export interface FlashcardResponse {
  id: UUID;
  lecture_id: UUID | null;
  front: string;
  back: string;
  due_at: string;
  source_refs: Array<{
    start_seconds: number;
    end_seconds: number;
  }>;
}

export type FlashcardReviewRating = 'again' | 'hard' | 'good' | 'easy';

export interface FlashcardReviewRequest {
  rating: FlashcardReviewRating;
}

export interface FlashcardReviewResponse {
  review_id: UUID;
  flashcard_id: UUID;
  rating: FlashcardReviewRating;
  reviewed_at: string;
  due_at: string;
  interval_days: number;
}

export interface FlashcardReviewHistoryItem {
  rating: FlashcardReviewRating;
  reviewed_at: string;
  interval_days_after: number;
  due_at_after: string;
}

export interface FlashcardReviewHistoryData {
  items: FlashcardReviewHistoryItem[];
  pagination: {
    limit: number;
    offset: number;
    total: number;
  };
}

export interface FlashcardReviewHistoryResponse {
  data: FlashcardReviewHistoryData;
}

export interface FlashcardProgressSummary {
  total_flashcards: number;
  due_flashcards: number;
  upcoming_flashcards: number;
  total_reviews: number;
  reviews_today: number;
  reviewed_flashcards: number;
}

export interface FlashcardProgressSummaryResponse {
  data: FlashcardProgressSummary;
}

export interface FlashcardListData {
  items: FlashcardResponse[];
  pagination: {
    limit: number;
    offset: number;
    total: number;
  };
}

export interface FlashcardListResponse {
  data: FlashcardListData;
}