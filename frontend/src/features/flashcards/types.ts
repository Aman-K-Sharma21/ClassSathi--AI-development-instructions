import type { ISODateTime, UUID } from '../../types/common';

/**
 * Flashcard & review types matching docs/api-contract.md Section 9.
 */
export interface FlashcardSourceRef {
  start_seconds?: number;
  end_seconds?: number;
}

export interface FlashcardItem {
  id: UUID;
  lecture_id: UUID;
  front: string;
  back: string;
  due_at: ISODateTime;
  source_refs: FlashcardSourceRef[];
}

export type FlashcardRating = 'again' | 'hard' | 'good' | 'easy';

export interface FlashcardReviewResponse {
  review_id: UUID;
  flashcard_id: UUID;
  rating: FlashcardRating;
  reviewed_at: ISODateTime;
  due_at: ISODateTime;
  interval_days: number;
}
