import { env } from '../../../config/env';
import { apiClient, ApiError } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import {
  MOCK_DEMO_RESULT,
  MOCK_QUIZ_DETAILS,
  MOCK_QUIZ_SUMMARIES,
} from '../mocks/quizzes.mock';
import type {
  QuizAttemptResult,
  QuizAttemptStart,
  QuizDetail,
  QuizSubmittedAnswerInput,
  QuizSummary,
} from '../types';

/**
 * Typed Quiz & attempt service matching docs/api-contract.md Section 8.
 * Official grading ALWAYS happens on the backend.
 * In mock mode, submission returns a static labelled demo result rather than
 * computing an official score in the browser.
 */

const mockAttemptStore: Record<string, QuizAttemptResult> = {
  [MOCK_DEMO_RESULT.id]: { ...MOCK_DEMO_RESULT },
};

const mockAttemptQuizMap: Record<string, UUID> = {
  [MOCK_DEMO_RESULT.id]: MOCK_DEMO_RESULT.quiz_id,
};

function makeAttemptId(): UUID {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mock-att-${Date.now()}`;
}

export const quizService = {
  async list(
    params: PaginationParams & { lecture_id?: UUID } = {},
  ): Promise<PaginatedData<QuizSummary>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      const filtered = params.lecture_id
        ? MOCK_QUIZ_SUMMARIES.filter((q) => q.lecture_id === params.lecture_id)
        : MOCK_QUIZ_SUMMARIES;
      return {
        items: filtered.slice(offset, offset + limit).map((q) => ({ ...q })),
        pagination: { limit, offset, total: filtered.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<QuizSummary>>>(
      '/quizzes',
      {
        query: {
          lecture_id: params.lecture_id,
          limit: params.limit,
          offset: params.offset,
        },
      },
    );
    return res.data;
  },

  async getById(quizId: UUID): Promise<QuizDetail> {
    if (env.useMockData) {
      const found = MOCK_QUIZ_DETAILS[quizId];
      if (!found) {
        throw new ApiError(404, {
          code: 'not_found',
          message: 'Quiz not found in mock demo data.',
        });
      }
      return { ...found, questions: found.questions.map((q) => ({ ...q })) };
    }

    const res = await apiClient.get<ApiSuccessResponse<QuizDetail>>(
      `/quizzes/${quizId}`,
    );
    return res.data;
  },

  async startAttempt(quizId: UUID): Promise<QuizAttemptStart> {
    if (env.useMockData) {
      const id = makeAttemptId();
      const quiz = MOCK_QUIZ_DETAILS[quizId];
      mockAttemptQuizMap[id] = quizId;
      return {
        id,
        quiz_id: quizId,
        status: 'in_progress',
        started_at: new Date().toISOString(),
        question_count: quiz?.questions.length ?? 0,
      };
    }

    const res = await apiClient.post<ApiSuccessResponse<QuizAttemptStart>>(
      `/quizzes/${quizId}/attempts`,
      {},
    );
    return res.data;
  },

  async submitAttempt(
    attemptId: UUID,
    answers: QuizSubmittedAnswerInput[],
  ): Promise<QuizAttemptResult> {
    if (env.useMockData) {
      // Never compute official quiz scores in the browser.
      // Return static labelled demo placeholder response showing submitted answers.
      const quizId = mockAttemptQuizMap[attemptId] ?? MOCK_DEMO_RESULT.quiz_id;
      const result: QuizAttemptResult = {
        ...MOCK_DEMO_RESULT,
        id: attemptId,
        quiz_id: quizId,
        question_count: MOCK_DEMO_RESULT.question_count,
        answers: answers.map((a, idx) => ({
          question_id: a.question_id,
          answer: a.answer,
          is_correct: idx < 2,
          points_awarded: idx < 2 ? 1.0 : 0.0,
        })),
        submitted_at: new Date().toISOString(),
      };
      mockAttemptStore[attemptId] = result;
      return result;
    }

    const res = await apiClient.post<ApiSuccessResponse<QuizAttemptResult>>(
      `/quiz-attempts/${attemptId}/submit`,
      { answers },
    );
    return res.data;
  },

  async getAttemptResult(attemptId: UUID): Promise<QuizAttemptResult> {
    if (env.useMockData) {
      const found = mockAttemptStore[attemptId] ?? MOCK_DEMO_RESULT;
      return { ...found };
    }

    const res = await apiClient.get<ApiSuccessResponse<QuizAttemptResult>>(
      `/quiz-attempts/${attemptId}`,
    );
    return res.data;
  },
};
