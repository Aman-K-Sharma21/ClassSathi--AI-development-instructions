import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import type {
  GenerateRevisionPlanInput,
  RevisionPlanDetail,
  RevisionPlanGeneratedData,
  RevisionPlanListData,
  RevisionPlanListParams,
  RevisionTaskStatus,
} from '../types';
import * as revisionService from '../services/revisionService';

export const revisionKeys = {
  all: ['revision'] as const,
  plans: () => [...revisionKeys.all, 'plans'] as const,
  planList: (params: Record<string, unknown>) =>
    [...revisionKeys.plans(), 'list', params] as const,
  planDetail: (planId: string) => [...revisionKeys.plans(), 'detail', planId] as const,
};

export function useRevisionPlansQuery(params: RevisionPlanListParams) {
  const normalized = {
    status: params.status,
    subjectId: params.subjectId ?? params.subject_id,
    limit: params.limit,
    offset: params.offset,
  };

  return useQuery<RevisionPlanListData>({
    queryKey: revisionKeys.planList(normalized as Record<string, unknown>),
    queryFn: ({ signal }) => revisionService.listRevisionPlans(params, signal),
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

export function useRevisionPlanQuery(planId: string, enabled = true) {
  return useQuery<RevisionPlanDetail>({
    queryKey: revisionKeys.planDetail(planId),
    queryFn: ({ signal }) => revisionService.getRevisionPlan(planId, signal),
    enabled: Boolean(planId) && enabled,
    staleTime: 30_000,
  });
}

export function useGenerateRevisionPlanMutation() {
  const queryClient = useQueryClient();

  return useMutation<RevisionPlanGeneratedData, unknown, GenerateRevisionPlanInput>({
    mutationFn: (input) => revisionService.generateRevisionPlan(input),
    retry: 0,
    onSuccess: (plan) => {
      queryClient.setQueryData(revisionKeys.planDetail(plan.id), plan);
      void queryClient.invalidateQueries({ queryKey: revisionKeys.plans() });
    },
  });
}

export function useUpdateRevisionTaskMutation(planId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ taskId, status }: { taskId: string; status: RevisionTaskStatus }) =>
      revisionService.updateRevisionTaskStatus(taskId, status),
    retry: 0,
    onSuccess: (task) => {
      queryClient.setQueryData<RevisionPlanDetail>(
        revisionKeys.planDetail(planId),
        (previous) => {
          if (!previous) return previous;
          return {
            ...previous,
            tasks: previous.tasks.map((item) =>
              item.id === task.id ? task : item,
            ),
          };
        },
      );
      void queryClient.invalidateQueries({ queryKey: revisionKeys.plans() });
    },
  });
}