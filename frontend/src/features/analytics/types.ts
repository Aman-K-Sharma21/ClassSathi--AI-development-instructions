import type { ISODateTime, UUID } from '../../types/common';

/**
 * Analytics & learning progress types matching docs/api-contract.md Sections 10 & 11.
 */
export interface AnalyticsPeriod {
  from: ISODateTime;
  to: ISODateTime;
}

export interface AiUsageSummary {
  input_tokens: number;
  output_tokens: number;
  transcription_seconds: number;
  quota_remaining_tokens: number;
  quota_remaining_transcription_seconds: number;
}

export interface AnalyticsOverview {
  period: AnalyticsPeriod;
  subjects_count: number;
  lectures_count: number;
  ready_lectures_count: number;
  quiz_attempts: number;
  average_quiz_score: number;
  flashcard_reviews: number;
  due_flashcards: number;
  weak_topics_count: number;
  ai_usage: AiUsageSummary;
}

export interface TopicMasteryItem {
  topic_key: string;
  subject_id?: UUID;
  mastery_score: number;
  evidence_count: number;
  weak_reason?: string | null;
  last_assessed_at?: ISODateTime;
}
