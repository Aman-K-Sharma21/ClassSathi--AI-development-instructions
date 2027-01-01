import type { ISODateTime, UUID } from '@/types/api';

export type AnalyticsPeriodDays = 7 | 30 | 90;

export interface AnalyticsPeriod {
  period_days: AnalyticsPeriodDays;
  start_date: string;
  end_date: string;
  start_at: ISODateTime;
  end_at: ISODateTime;
  timezone: string;
  timezone_fallback: boolean;
}

export interface QuizAnalytics {
  submitted_attempts: number;
  graded_questions: number;
  correct_answers: number;
  accuracy_percentage: number | null;
  average_quiz_percentage: number | null;
}

export interface FlashcardRatingCounts {
  again: number;
  hard: number;
  good: number;
  easy: number;
}

export interface FlashcardAnalytics {
  total_reviews: number;
  rating_counts: FlashcardRatingCounts;
  distinct_reviewed_flashcards: number;
  due_flashcards: number;
  overdue_flashcards: number;
}

export interface RevisionProgress {
  total_tasks: number;
  completed_tasks: number;
  pending_tasks: number;
  skipped_tasks: number;
  completion_percentage: number | null;
}

export interface LearningGapDistribution {
  weak: number;
  developing: number;
  strong: number;
  insufficient_evidence: number;
  total_topics: number;
}

export interface OverallAnalytics {
  quizzes: QuizAnalytics;
  flashcards: FlashcardAnalytics;
  revision: RevisionProgress;
}

export interface SubjectAnalytics {
  subject_id: UUID;
  subject_name: string;
  quizzes: QuizAnalytics;
  flashcards: FlashcardAnalytics;
  revision: RevisionProgress;
  learning_gaps: LearningGapDistribution;
}

export interface LearningActivityDay {
  activity_date: string;
  quiz_attempts: number;
  flashcard_reviews: number;
  completed_revision_tasks: number;
  total_events: number;
}

export interface LearningAnalytics {
  period: AnalyticsPeriod;
  overall: OverallAnalytics;
  learning_gaps: LearningGapDistribution;
  subjects: SubjectAnalytics[];
  activity_timeline: LearningActivityDay[];
}

export interface AnalyticsOverviewParams {
  periodDays: AnalyticsPeriodDays;
  subjectId?: string;
}