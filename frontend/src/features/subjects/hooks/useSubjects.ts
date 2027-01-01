import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import {
  createSubject,
  deleteSubject,
  listSubjects,
  updateSubject,
} from '../services/subjectService';
import type {
  SubjectListData,
  SubjectListParams,
  UpdateSubjectInput,
} from '../types';

export const subjectKeys = {
  all: ['subjects'] as const,
  lists: () => [...subjectKeys.all, 'list'] as const,
  list: (params: SubjectListParams) =>
    [...subjectKeys.lists(), { limit: params.limit, offset: params.offset }] as const,
  details: () => [...subjectKeys.all, 'detail'] as const,
  detail: (subjectId: string) =>
    [...subjectKeys.details(), subjectId] as const,
};

/** Retry once for network and server faults, never for client errors. */
export function shouldRetrySubjectRequest(
  failureCount: number,
  error: unknown,
): boolean {
  if (failureCount >= 1) {
    return false;
  }

  if (isApiError(error)) {
    return error.status === 0 || error.status >= 500;
  }

  return false;
}

export function useSubjectsQuery(params: SubjectListParams) {
  return useQuery<SubjectListData>({
    queryKey: subjectKeys.list(params),
    queryFn: ({ signal }) => listSubjects(params, signal),
    placeholderData: keepPreviousData,
    retry: shouldRetrySubjectRequest,
    retryDelay: 300,
  });
}

export function useCreateSubjectMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: createSubject,
    retry: 0,
    onSuccess: (subject) => {
      queryClient.setQueryData(subjectKeys.detail(subject.id), subject);
      void queryClient.invalidateQueries({ queryKey: subjectKeys.lists() });
    },
  });
}

export interface UpdateSubjectVariables {
  subjectId: string;
  changes: UpdateSubjectInput;
}

export function useUpdateSubjectMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ subjectId, changes }: UpdateSubjectVariables) =>
      updateSubject(subjectId, changes),
    retry: 0,
    onSuccess: (subject) => {
      queryClient.setQueryData(subjectKeys.detail(subject.id), subject);
      void queryClient.invalidateQueries({ queryKey: subjectKeys.lists() });
    },
  });
}

export function useDeleteSubjectMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: deleteSubject,
    retry: 0,
    onSuccess: (_data, subjectId) => {
      queryClient.removeQueries({ queryKey: subjectKeys.detail(subjectId) });
      void queryClient.invalidateQueries({ queryKey: subjectKeys.lists() });
    },
  });
}
