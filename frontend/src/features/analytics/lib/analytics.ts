import { isApiError } from '@/lib/errors';
import type {
  AnalyticsPeriodDays,
  LearningActivityDay,
  LearningGapDistribution,
  SubjectAnalytics,
} from '../types';

export const ANALYTICS_PERIODS: AnalyticsPeriodDays[] = [7, 30, 90];

export function formatPercent(value: number | null): string {
  if (value === null) return '—';
  return `${Math.round(value)}%`;
}

export function formatDecimal(value: number | null): string {
  if (value === null) return '—';
  return value.toFixed(1);
}

export function gapDistributionChartData(distribution: LearningGapDistribution) {
  return [
    { name: 'Weak', value: distribution.weak },
    { name: 'Developing', value: distribution.developing },
    { name: 'Strong', value: distribution.strong },
    { name: 'Insufficient evidence', value: distribution.insufficient_evidence },
  ].filter((item) => item.value > 0);
}

export function subjectComparisonChartData(subjects: SubjectAnalytics[]) {
  return subjects.map((subject) => ({
    name: subject.subject_name,
    accuracy: subject.quizzes.accuracy_percentage ?? 0,
    completion: subject.revision.completion_percentage ?? 0,
    reviews: subject.flashcards.total_reviews,
  }));
}

export function activityChartData(days: LearningActivityDay[]) {
  return days.map((day) => ({
    date: day.activity_date,
    quizzes: day.quiz_attempts,
    flashcards: day.flashcard_reviews,
    revision: day.completed_revision_tasks,
    total: day.total_events,
  }));
}

export function hasActivity(days: LearningActivityDay[]): boolean {
  return days.some((day) => day.total_events > 0);
}

export function learningGapTotal(distribution: LearningGapDistribution): number {
  return distribution.total_topics;
}

export function getAnalyticsErrorMessage(error: unknown): string {
  if (!isApiError(error)) {
    return 'The analytics request failed. Please try again.';
  }
  if (error.status === 404) return 'The selected subject was not found.';
  if (error.status === 422) return 'The analytics request was invalid.';
  if (error.status === 0) return 'Could not connect to the ClassSathi API.';
  if (error.status >= 500) return 'The analytics service failed. Please try again.';
  return error.message || 'The analytics request failed. Please try again.';
}