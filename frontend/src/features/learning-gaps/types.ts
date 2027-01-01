import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export type LearningGapClassification =
  | 'weak'
  | 'developing'
  | 'strong'
  | 'insufficient_evidence';

export interface LearningGap {
  topic_key: string;
  topic_name: string;
  subject_id: UUID | null;
  mastery_score: number;
  classification: LearningGapClassification;
  evidence_count: number;
  quiz_evidence_count: number | null;
  flashcard_evidence_count: number | null;
  weak_reason: string | null;
  last_assessed_at: ISODateTime | null;
}

export interface LearningGapListData {
  items: LearningGap[];
  pagination: PaginationMeta;
}

export interface LearningGapDetectionData {
  items: LearningGap[];
}

export interface LearningGapListParams {
  subjectId?: string;
  subject_id?: string;
  classification?: LearningGapClassification;
  limit: number;
  offset: number;
}

export interface DetectLearningGapsInput {
  subjectId?: string;
  lectureId?: string;
  subject_id?: string;
  lecture_id?: string;
}