import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  AnalyticsOverviewParams,
  FlashcardAnalytics,
  FlashcardRatingCounts,
  LearningActivityDay,
  LearningAnalytics,
  LearningGapDistribution,
  QuizAnalytics,
  RevisionProgress,
  SubjectAnalytics,
} from '../types';

function analyticsPath(): string {
  return '/analytics/overview';
}

function parseQuiz(value: unknown): QuizAnalytics {
  if (
    !isRecord(value) ||
    typeof value.submitted_attempts !== 'number' ||
    !Number.isInteger(value.submitted_attempts) ||
    value.submitted_attempts < 0 ||
    typeof value.graded_questions !== 'number' ||
    !Number.isInteger(value.graded_questions) ||
    value.graded_questions < 0 ||
    typeof value.correct_answers !== 'number' ||
    !Number.isInteger(value.correct_answers) ||
    value.correct_answers < 0 ||
    (value.accuracy_percentage !== null &&
      typeof value.accuracy_percentage !== 'number') ||
    (value.average_quiz_percentage !== null &&
      typeof value.average_quiz_percentage !== 'number')
  ) {
    throw new Error('The server returned invalid quiz analytics.');
  }

  return {
    submitted_attempts: value.submitted_attempts,
    graded_questions: value.graded_questions,
    correct_answers: value.correct_answers,
    accuracy_percentage: value.accuracy_percentage,
    average_quiz_percentage: value.average_quiz_percentage,
  };
}

function parseRatingCounts(value: unknown): FlashcardRatingCounts {
  if (
    !isRecord(value) ||
    typeof value.again !== 'number' ||
    !Number.isInteger(value.again) ||
    value.again < 0 ||
    typeof value.hard !== 'number' ||
    !Number.isInteger(value.hard) ||
    value.hard < 0 ||
    typeof value.good !== 'number' ||
    !Number.isInteger(value.good) ||
    value.good < 0 ||
    typeof value.easy !== 'number' ||
    !Number.isInteger(value.easy) ||
    value.easy < 0
  ) {
    throw new Error('The server returned invalid flashcard rating counts.');
  }

  return {
    again: value.again,
    hard: value.hard,
    good: value.good,
    easy: value.easy,
  };
}

function parseFlashcards(value: unknown): FlashcardAnalytics {
  if (
    !isRecord(value) ||
    typeof value.total_reviews !== 'number' ||
    !Number.isInteger(value.total_reviews) ||
    value.total_reviews < 0 ||
    typeof value.distinct_reviewed_flashcards !== 'number' ||
    !Number.isInteger(value.distinct_reviewed_flashcards) ||
    value.distinct_reviewed_flashcards < 0 ||
    typeof value.due_flashcards !== 'number' ||
    !Number.isInteger(value.due_flashcards) ||
    value.due_flashcards < 0 ||
    typeof value.overdue_flashcards !== 'number' ||
    !Number.isInteger(value.overdue_flashcards) ||
    value.overdue_flashcards < 0
  ) {
    throw new Error('The server returned invalid flashcard analytics.');
  }

  return {
    total_reviews: value.total_reviews,
    rating_counts: parseRatingCounts(value.rating_counts),
    distinct_reviewed_flashcards: value.distinct_reviewed_flashcards,
    due_flashcards: value.due_flashcards,
    overdue_flashcards: value.overdue_flashcards,
  };
}

function parseRevision(value: unknown): RevisionProgress {
  if (
    !isRecord(value) ||
    typeof value.total_tasks !== 'number' ||
    !Number.isInteger(value.total_tasks) ||
    value.total_tasks < 0 ||
    typeof value.completed_tasks !== 'number' ||
    !Number.isInteger(value.completed_tasks) ||
    value.completed_tasks < 0 ||
    typeof value.pending_tasks !== 'number' ||
    !Number.isInteger(value.pending_tasks) ||
    value.pending_tasks < 0 ||
    typeof value.skipped_tasks !== 'number' ||
    !Number.isInteger(value.skipped_tasks) ||
    value.skipped_tasks < 0 ||
    (value.completion_percentage !== null &&
      typeof value.completion_percentage !== 'number')
  ) {
    throw new Error('The server returned invalid revision analytics.');
  }

  return {
    total_tasks: value.total_tasks,
    completed_tasks: value.completed_tasks,
    pending_tasks: value.pending_tasks,
    skipped_tasks: value.skipped_tasks,
    completion_percentage: value.completion_percentage,
  };
}

function parseGapDistribution(value: unknown): LearningGapDistribution {
  if (
    !isRecord(value) ||
    typeof value.weak !== 'number' ||
    !Number.isInteger(value.weak) ||
    value.weak < 0 ||
    typeof value.developing !== 'number' ||
    !Number.isInteger(value.developing) ||
    value.developing < 0 ||
    typeof value.strong !== 'number' ||
    !Number.isInteger(value.strong) ||
    value.strong < 0 ||
    typeof value.insufficient_evidence !== 'number' ||
    !Number.isInteger(value.insufficient_evidence) ||
    value.insufficient_evidence < 0 ||
    typeof value.total_topics !== 'number' ||
    !Number.isInteger(value.total_topics) ||
    value.total_topics < 0
  ) {
    throw new Error('The server returned invalid learning-gap distribution.');
  }

  return {
    weak: value.weak,
    developing: value.developing,
    strong: value.strong,
    insufficient_evidence: value.insufficient_evidence,
    total_topics: value.total_topics,
  };
}

function parseSubject(value: unknown): SubjectAnalytics {
  if (
    !isRecord(value) ||
    typeof value.subject_id !== 'string' ||
    typeof value.subject_name !== 'string'
  ) {
    throw new Error('The server returned invalid subject analytics.');
  }

  return {
    subject_id: value.subject_id,
    subject_name: value.subject_name,
    quizzes: parseQuiz(value.quizzes),
    flashcards: parseFlashcards(value.flashcards),
    revision: parseRevision(value.revision),
    learning_gaps: parseGapDistribution(value.learning_gaps),
  };
}

function parseActivityDay(value: unknown): LearningActivityDay {
  if (
    !isRecord(value) ||
    typeof value.activity_date !== 'string' ||
    typeof value.quiz_attempts !== 'number' ||
    !Number.isInteger(value.quiz_attempts) ||
    value.quiz_attempts < 0 ||
    typeof value.flashcard_reviews !== 'number' ||
    !Number.isInteger(value.flashcard_reviews) ||
    value.flashcard_reviews < 0 ||
    typeof value.completed_revision_tasks !== 'number' ||
    !Number.isInteger(value.completed_revision_tasks) ||
    value.completed_revision_tasks < 0 ||
    typeof value.total_events !== 'number' ||
    !Number.isInteger(value.total_events) ||
    value.total_events < 0
  ) {
    throw new Error('The server returned invalid activity data.');
  }

  return {
    activity_date: value.activity_date,
    quiz_attempts: value.quiz_attempts,
    flashcard_reviews: value.flashcard_reviews,
    completed_revision_tasks: value.completed_revision_tasks,
    total_events: value.total_events,
  };
}

export function parseLearningAnalytics(value: unknown): LearningAnalytics {
  if (!isRecord(value)) {
    throw new Error('The server returned invalid analytics data.');
  }

  const period = value.period;
  if (
    !isRecord(period) ||
    (period.period_days !== 7 && period.period_days !== 30 && period.period_days !== 90) ||
    typeof period.start_date !== 'string' ||
    typeof period.end_date !== 'string' ||
    typeof period.start_at !== 'string' ||
    typeof period.end_at !== 'string' ||
    typeof period.timezone !== 'string' ||
    typeof period.timezone_fallback !== 'boolean'
  ) {
    throw new Error('The server returned an invalid analytics period.');
  }

  const overall = value.overall;
  if (!isRecord(overall)) {
    throw new Error('The server returned invalid overall analytics.');
  }

  if (!Array.isArray(value.subjects)) {
    throw new Error('The server returned invalid subject analytics.');
  }

  if (!Array.isArray(value.activity_timeline)) {
    throw new Error('The server returned invalid activity timeline.');
  }

  return {
    period: {
      period_days: period.period_days,
      start_date: period.start_date,
      end_date: period.end_date,
      start_at: period.start_at,
      end_at: period.end_at,
      timezone: period.timezone,
      timezone_fallback: period.timezone_fallback,
    },
    overall: {
      quizzes: parseQuiz(overall.quizzes),
      flashcards: parseFlashcards(overall.flashcards),
      revision: parseRevision(overall.revision),
    },
    learning_gaps: parseGapDistribution(value.learning_gaps),
    subjects: value.subjects.map(parseSubject),
    activity_timeline: value.activity_timeline.map(parseActivityDay),
  };
}

export async function getLearningAnalytics(
  params: AnalyticsOverviewParams,
  signal?: AbortSignal,
): Promise<LearningAnalytics> {
  const query: Record<string, string | number> = {
    period_days: params.periodDays,
  };
  if (params.subjectId) query.subject_id = params.subjectId;

  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    analyticsPath(),
    { query, signal },
  );

  return parseLearningAnalytics(response.data);
}