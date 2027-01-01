import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import { subjectKeys } from '@/features/subjects/hooks/useSubjects';
import { getSubject } from '@/features/subjects/services/subjectService';
import type { Subject } from '@/features/subjects/types';
import {
  createLecture,
  deleteLecture,
  getLecture,
  listLectures,
  updateLecture,
} from '../services/lectureService';
import type {
  CreateLectureInput,
  Lecture,
  LectureListData,
  LectureListParams,
  UpdateLectureInput,
} from '../types';

const DETAIL_STALE_TIME_MS = 30_000;

export const lectureKeys = {
  all: ['lectures'] as const,
  lists: () => [...lectureKeys.all, 'list'] as const,
  subjectLists: (subjectId: string) =>
    [...lectureKeys.lists(), subjectId] as const,
  list: (subjectId: string, params: LectureListParams) =>
    [
      ...lectureKeys.subjectLists(subjectId),
      { limit: params.limit, offset: params.offset },
    ] as const,
  details: () => [...lectureKeys.all, 'detail'] as const,
  detail: (lectureId: string) =>
    [...lectureKeys.details(), lectureId] as const,
  processing: (lectureId: string) =>
    [...lectureKeys.all, 'processing', lectureId] as const,
  transcript: (lectureId: string) =>
    [...lectureKeys.all, 'transcript', lectureId] as const,
};

/** Retry once for network and server faults, never for client errors. */
export function shouldRetryLectureRequest(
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

/** Reuse the subject detail cache owned by the subjects feature. */
export function useSubjectDetailQuery(subjectId: string) {
  return useQuery<Subject>({
    queryKey: subjectKeys.detail(subjectId),
    queryFn: ({ signal }) => getSubject(subjectId, signal),
    enabled: Boolean(subjectId),
    staleTime: DETAIL_STALE_TIME_MS,
    retry: shouldRetryLectureRequest,
    retryDelay: 300,
  });
}

export function useLecturesQuery(
  subjectId: string,
  params: LectureListParams,
) {
  return useQuery<LectureListData>({
    queryKey: lectureKeys.list(subjectId, params),
    queryFn: ({ signal }) => listLectures(subjectId, params, signal),
    enabled: Boolean(subjectId),
    placeholderData: keepPreviousData,
    retry: shouldRetryLectureRequest,
    retryDelay: 300,
  });
}

export function useLectureQuery(lectureId: string) {
  return useQuery<Lecture>({
    queryKey: lectureKeys.detail(lectureId),
    queryFn: ({ signal }) => getLecture(lectureId, signal),
    enabled: Boolean(lectureId),
    staleTime: DETAIL_STALE_TIME_MS,
    retry: shouldRetryLectureRequest,
    retryDelay: 300,
  });
}

export interface CreateLectureVariables {
  subjectId: string;
  input: CreateLectureInput;
}

export function useCreateLectureMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ subjectId, input }: CreateLectureVariables) =>
      createLecture(subjectId, input),
    retry: 0,
    onSuccess: (lecture) => {
      queryClient.setQueryData(lectureKeys.detail(lecture.id), lecture);
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(lecture.subject_id),
      });
      void queryClient.invalidateQueries({
        queryKey: subjectKeys.detail(lecture.subject_id),
      });
    },
  });
}

export interface UpdateLectureVariables {
  lectureId: string;
  changes: UpdateLectureInput;
}

export function useUpdateLectureMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ lectureId, changes }: UpdateLectureVariables) =>
      updateLecture(lectureId, changes),
    retry: 0,
    onSuccess: (lecture) => {
      queryClient.setQueryData(lectureKeys.detail(lecture.id), lecture);
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(lecture.subject_id),
      });
      void queryClient.invalidateQueries({
        queryKey: subjectKeys.detail(lecture.subject_id),
      });
    },
  });
}

export interface DeleteLectureVariables {
  lectureId: string;
  subjectId: string;
}

export function useDeleteLectureMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ lectureId }: DeleteLectureVariables) =>
      deleteLecture(lectureId),
    retry: 0,
    onSuccess: (_data, { lectureId, subjectId }) => {
      queryClient.removeQueries({
        queryKey: lectureKeys.detail(lectureId),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(subjectId),
      });
      void queryClient.invalidateQueries({
        queryKey: subjectKeys.detail(subjectId),
      });
    },
  });
}
