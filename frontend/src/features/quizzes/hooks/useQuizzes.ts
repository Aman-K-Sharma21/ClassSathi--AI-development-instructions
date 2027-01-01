import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import { lectureKeys } from '@/features/lectures/hooks/useLectures';
import * as quizService from '../services/quizService';
import type {
  Quiz,
  QuizAttempt,
  QuizAttemptListData,
  QuizAttemptSubmitInput,
  QuizGenerateInput,
  QuizAttemptListParams,
  QuizListData,
  QuizListParams,
} from '../types';
import { QUIZ_LIST_STALE_TIME_MS, QUIZ_DETAIL_STALE_TIME_MS, QUIZ_ATTEMPT_STALE_TIME_MS } from '../lib/quizzes';

export const quizKeys = {
  all: ['quizzes'] as const,
  lists: () => [...quizKeys.all, 'list'] as const,
  list: (params: QuizListParams) =>
    [...quizKeys.lists(), { lecture_id: params.lecture_id, limit: params.limit, offset: params.offset }] as const,
  details: () => [...quizKeys.all, 'detail'] as const,
  detail: (quizId: string) => [...quizKeys.details(), quizId] as const,
  attempts: (quizId: string) => [...quizKeys.detail(quizId), 'attempts'] as const,
  attempt: (attemptId: string) => [...quizKeys.all, 'attempt', attemptId] as const,
};

export function useQuizListQuery(params: QuizListParams) {
  return useQuery<QuizListData>({
    queryKey: quizKeys.list(params),
    queryFn: ({ signal }) => quizService.listQuizzes(params, signal),
    enabled: Boolean(params.lecture_id || params.limit),
    placeholderData: keepPreviousData,
    staleTime: QUIZ_LIST_STALE_TIME_MS,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error) && error.status === 0) return false;
      return true;
    },
    retryDelay: 300,
  });
}

export function useQuizDetailQuery(quizId: string) {
  return useQuery<Quiz>({
    queryKey: quizKeys.detail(quizId),
    queryFn: ({ signal }) => quizService.getQuiz(quizId, signal),
    enabled: Boolean(quizId),
    staleTime: QUIZ_DETAIL_STALE_TIME_MS,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error) && error.status === 0) return false;
      return true;
    },
    retryDelay: 300,
  });
}

export function useQuizAttemptQuery(attemptId: string) {
  return useQuery<QuizAttempt>({
    queryKey: quizKeys.attempt(attemptId),
    queryFn: ({ signal }) => quizService.getQuizAttempt(attemptId, signal),
    enabled: Boolean(attemptId),
    staleTime: QUIZ_ATTEMPT_STALE_TIME_MS,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error) && error.status === 0) return false;
      return true;
    },
    retryDelay: 300,
  });
}

export function useQuizAttemptsQuery(
  quizId: string,
  params: QuizAttemptListParams,
) {
  return useQuery<QuizAttemptListData>({
    queryKey: quizKeys.attempts(quizId),
    queryFn: ({ signal }) => quizService.listQuizAttempts(quizId, params, signal),
    enabled: Boolean(quizId),
    placeholderData: keepPreviousData,
    staleTime: QUIZ_ATTEMPT_STALE_TIME_MS,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error) && error.status === 0) return false;
      return true;
    },
    retryDelay: 300,
  });
}

export interface GenerateQuizVariables {
  lectureId: string;
  input: QuizGenerateInput;
}

export function useGenerateQuizMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      lectureId,
      input,
    }: GenerateQuizVariables) => quizService.generateQuiz(lectureId, input),
    retry: 0,
    onSuccess: (_quiz, { lectureId }) => {
      void queryClient.invalidateQueries({
        queryKey: quizKeys.lists(),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(lectureId),
      });
    },
    onError: (error) => {
      if (isApiError(error)) {
        void queryClient.invalidateQueries({
          queryKey: quizKeys.lists(),
        });
      }
    },
  });
}

export interface StartQuizAttemptVariables {
  quizId: string;
}

export function useStartQuizAttemptMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ quizId }: StartQuizAttemptVariables) =>
      quizService.startQuizAttempt(quizId),
    retry: 0,
    onSuccess: (attempt) => {
      void queryClient.invalidateQueries({
        queryKey: quizKeys.attempts(attempt.quiz_id),
      });
    },
    onError: (error) => {
      if (isApiError(error)) {
        void queryClient.invalidateQueries({
          queryKey: quizKeys.detail(error.requestId ?? ''),
        });
      }
    },
  });
}

export interface SubmitQuizAttemptVariables {
  attemptId: string;
  input: QuizAttemptSubmitInput;
}

export function useSubmitQuizAttemptMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      attemptId,
      input,
    }: SubmitQuizAttemptVariables) =>
      quizService.submitQuizAttempt(attemptId, input),
    retry: 0,
    onSuccess: (attempt) => {
      void queryClient.invalidateQueries({
        queryKey: quizKeys.attempt(attempt.id),
      });
      void queryClient.invalidateQueries({
        queryKey: quizKeys.attempts(attempt.quiz_id),
      });
    },
    onError: (error, { attemptId }) => {
      if (isApiError(error) && error.status === 409) {
        // Do not retry; preserve existing attempt data.
        void queryClient.invalidateQueries({
          queryKey: quizKeys.attempt(attemptId),
        });
      } else if (isApiError(error)) {
        void queryClient.invalidateQueries({
          queryKey: quizKeys.attempt(attemptId),
        });
      }
    },
  });
}