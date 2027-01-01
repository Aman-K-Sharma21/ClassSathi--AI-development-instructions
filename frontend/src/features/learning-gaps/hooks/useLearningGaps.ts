import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import type {
  LearningGapDetectionData,
  LearningGapListData,
  LearningGapListParams,
} from '../types';
import * as learningGapService from '../services/learningGapService';

export const learningGapKeys = {
  all: ['learning-gaps'] as const,
  lists: () => [...learningGapKeys.all, 'list'] as const,
  list: (params: Record<string, unknown>) =>
    [...learningGapKeys.lists(), params] as const,
};

export function useLearningGapsQuery(params: LearningGapListParams) {
  const normalized = {
    subjectId: params.subjectId ?? params.subject_id,
    classification: params.classification,
    limit: params.limit,
    offset: params.offset,
  };

  return useQuery<LearningGapListData>({
    queryKey: learningGapKeys.list(normalized as Record<string, unknown>),
    queryFn: ({ signal }) => learningGapService.listLearningGaps(params, signal),
    placeholderData: keepPreviousData,
    staleTime: 60_000,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error)) {
        return error.status === 0 || error.status >= 500;
      }
      return false;
    },
    retryDelay: 300,
  });
}

export function useDetectLearningGapsMutation() {
  const queryClient = useQueryClient();

  return useMutation<LearningGapDetectionData, unknown, Parameters<typeof learningGapService.detectLearningGaps>[0]>({
    mutationFn: (input) => learningGapService.detectLearningGaps(input),
    retry: 0,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: learningGapKeys.lists() });
    },
  });
}