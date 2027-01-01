import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  Quiz,
  QuizAttempt,
  QuizAttemptAnswer,
  QuizAttemptListData,
  QuizAttemptListParams,
  QuizAttemptStart,
  QuizAttemptSubmitInput,
  QuizGenerateInput,
  QuizListData,
  QuizListItem,
  QuizAttemptSummary,
  QuizListParams,
} from '../types';

function quizzesPath(suffix = ''): string {
  return `/quizzes${suffix}`;
}

function lectureQuizzesPath(lectureId: string): string {
  return `/lectures/${encodeURIComponent(lectureId)}/quizzes`;
}

function quizPath(quizId: string): string {
  return `/quizzes/${encodeURIComponent(quizId)}`;
}

function quizAttemptsPath(quizId: string): string {
  return `${quizPath(quizId)}/attempts`;
}

function quizAttemptPath(attemptId: string): string {
  return `/quiz-attempts/${encodeURIComponent(attemptId)}`;
}

function parseQuestion(value: unknown): Quiz['questions'][number] {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    typeof value.position !== 'number' ||
    !Number.isInteger(value.position) ||
    (value.question_type !== 'multiple_choice') ||
    typeof value.prompt !== 'string' ||
    (value.options !== null &&
      (!Array.isArray(value.options) ||
        !value.options.every((item) => typeof item === 'string')))
  ) {
    throw new Error('The server returned an invalid quiz question.');
  }

  return {
    id: value.id,
    position: value.position,
    question_type: value.question_type,
    prompt: value.prompt,
    options: Array.isArray(value.options)
      ? (value.options as string[])
      : null,
  };
}

export function parseQuiz(value: unknown): Quiz {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    typeof value.title !== 'string' ||
    !Array.isArray(value.questions)
  ) {
    throw new Error('The server returned an invalid quiz.');
  }

  return {
    id: value.id,
    title: value.title,
    questions: value.questions.map(parseQuestion),
  };
}

function parseQuizListItem(value: unknown): QuizListItem {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    (value.lecture_id !== null && typeof value.lecture_id !== 'string') ||
    typeof value.title !== 'string' ||
    typeof value.question_count !== 'number' ||
    !Number.isInteger(value.question_count) ||
    typeof value.created_at !== 'string'
  ) {
    throw new Error('The server returned an invalid quiz list item.');
  }

  return {
    id: value.id,
    lecture_id: value.lecture_id,
    title: value.title,
    question_count: value.question_count,
    created_at: value.created_at,
  };
}

export function parseQuizListData(value: unknown): QuizListData {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    throw new Error('The server returned an invalid quiz list.');
  }

  const pagination = value.pagination;
  if (
    !isRecord(pagination) ||
    typeof pagination.limit !== 'number' ||
    !Number.isInteger(pagination.limit) ||
    pagination.limit < 1 ||
    typeof pagination.offset !== 'number' ||
    !Number.isInteger(pagination.offset) ||
    pagination.offset < 0 ||
    typeof pagination.total !== 'number' ||
    !Number.isInteger(pagination.total) ||
    pagination.total < 0
  ) {
    throw new Error('The server returned invalid quiz pagination.');
  }

  return {
    items: value.items.map(parseQuizListItem),
    pagination: {
      limit: pagination.limit,
      offset: pagination.offset,
      total: pagination.total,
    },
  };
}

function parseAttemptSummary(value: unknown): QuizAttemptSummary {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    typeof value.quiz_id !== 'string' ||
    (value.status !== 'in_progress' &&
      value.status !== 'submitted' &&
      value.status !== 'expired') ||
    (value.score !== null && typeof value.score !== 'number') ||
    (value.correct_count !== null &&
      (typeof value.correct_count !== 'number' ||
        !Number.isInteger(value.correct_count))) ||
    (value.question_count !== null &&
      (typeof value.question_count !== 'number' ||
        !Number.isInteger(value.question_count))) ||
    typeof value.started_at !== 'string' ||
    (value.submitted_at !== null && typeof value.submitted_at !== 'string')
  ) {
    throw new Error('The server returned an invalid quiz attempt summary.');
  }

  return {
    id: value.id,
    quiz_id: value.quiz_id,
    status: value.status,
    score: value.score,
    correct_count: value.correct_count,
    question_count: value.question_count,
    started_at: value.started_at,
    submitted_at: value.submitted_at,
  };
}

function parseAttemptAnswer(value: unknown): QuizAttemptAnswer {
  if (
    !isRecord(value) ||
    typeof value.question_id !== 'string' ||
    typeof value.answer !== 'string' ||
    (value.is_correct !== null && typeof value.is_correct !== 'boolean') ||
    (value.points_awarded !== null &&
      typeof value.points_awarded !== 'number') ||
    (value.explanation !== null && typeof value.explanation !== 'string')
  ) {
    throw new Error('The server returned an invalid quiz attempt answer.');
  }

  return {
    question_id: value.question_id,
    answer: value.answer,
    is_correct: value.is_correct,
    points_awarded: value.points_awarded,
    explanation: value.explanation,
  };
}

export function parseQuizAttempt(value: unknown): QuizAttempt {
  const summary = parseAttemptSummary(value);
  if (!isRecord(value) || !Array.isArray(value.answers)) {
    throw new Error('The server returned an invalid quiz attempt.');
  }

  return {
    ...summary,
    answers: value.answers.map(parseAttemptAnswer),
  };
}

export function parseQuizAttemptStart(value: unknown): QuizAttemptStart {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    typeof value.quiz_id !== 'string' ||
    (value.status !== 'in_progress' &&
      value.status !== 'submitted' &&
      value.status !== 'expired') ||
    typeof value.started_at !== 'string' ||
    (value.question_count !== null &&
      (typeof value.question_count !== 'number' ||
        !Number.isInteger(value.question_count)))
  ) {
    throw new Error('The server returned an invalid quiz attempt start.');
  }

  return {
    id: value.id,
    quiz_id: value.quiz_id,
    status: value.status,
    started_at: value.started_at,
    question_count: value.question_count,
  };
}

export function parseQuizAttemptListData(value: unknown): QuizAttemptListData {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    throw new Error('The server returned an invalid quiz attempt list.');
  }

  const pagination = value.pagination;
  if (
    !isRecord(pagination) ||
    typeof pagination.limit !== 'number' ||
    !Number.isInteger(pagination.limit) ||
    pagination.limit < 1 ||
    typeof pagination.offset !== 'number' ||
    !Number.isInteger(pagination.offset) ||
    pagination.offset < 0 ||
    typeof pagination.total !== 'number' ||
    !Number.isInteger(pagination.total) ||
    pagination.total < 0
  ) {
    throw new Error('The server returned invalid quiz attempt pagination.');
  }

  return {
    items: value.items.map(parseAttemptSummary),
    pagination: {
      limit: pagination.limit,
      offset: pagination.offset,
      total: pagination.total,
    },
  };
}

export async function listQuizzes(
  params: QuizListParams,
  signal?: AbortSignal,
): Promise<QuizListData> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    quizzesPath(),
    {
      query: {
        lecture_id: params.lecture_id,
        limit: params.limit,
        offset: params.offset,
      },
      signal,
    },
  );

  return parseQuizListData(response.data);
}

export async function getQuiz(
  quizId: string,
  signal?: AbortSignal,
): Promise<Quiz> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    quizPath(quizId),
    { signal },
  );

  return parseQuiz(response.data);
}

export async function generateQuiz(
  lectureId: string,
  input: QuizGenerateInput,
): Promise<Quiz> {
  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    lectureQuizzesPath(lectureId),
    {
      title: input.title,
      question_count: input.question_count,
      difficulty: input.difficulty,
      question_types: input.question_types,
    },
  );

  return parseQuiz(response.data);
}

export async function startQuizAttempt(
  quizId: string,
  signal?: AbortSignal,
): Promise<QuizAttemptStart> {
  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    quizAttemptsPath(quizId),
    {},
    { signal },
  );

  return parseQuizAttemptStart(response.data);
}

export async function getQuizAttempt(
  attemptId: string,
  signal?: AbortSignal,
): Promise<QuizAttempt> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    quizAttemptPath(attemptId),
    { signal },
  );

  return parseQuizAttempt(response.data);
}

export async function listQuizAttempts(
  quizId: string,
  params: QuizAttemptListParams,
  signal?: AbortSignal,
): Promise<QuizAttemptListData> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    quizAttemptsPath(quizId),
    {
      query: { limit: params.limit, offset: params.offset },
      signal,
    },
  );

  return parseQuizAttemptListData(response.data);
}

export async function submitQuizAttempt(
  attemptId: string,
  input: QuizAttemptSubmitInput,
  signal?: AbortSignal,
): Promise<QuizAttempt> {
  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    `${quizAttemptPath(attemptId)}/submit`,
    input,
    { signal },
  );

  return parseQuizAttempt(response.data);
}