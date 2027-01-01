import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import { lectureKeys } from '@/features/lectures/hooks/useLectures';
import { syncLectureProcessingCache } from '@/features/lectures/hooks/useLectureProcessing';
import type {
  LectureProcessing,
  LectureProcessingStatus,
} from '@/features/lectures/types';
import {
  NOTE_DETAIL_STALE_TIME_MS,
  NOTES_LIST_STALE_TIME_MS,
} from '../lib/notes';
import {
  generateLectureNotes,
  getLectureNote,
  listLectureNotes,
} from '../services/notesService';
import type {
  LectureNote,
  LectureNoteListData,
  NoteListParams,
} from '../types';

export const noteKeys = {
  all: ['notes'] as const,
  lecture: (lectureId: string) =>
    [...noteKeys.all, 'lecture', lectureId] as const,
  lectureLists: (lectureId: string) =>
    [...noteKeys.lecture(lectureId), 'list'] as const,
  list: (lectureId: string, params: NoteListParams) =>
    [
      ...noteKeys.lectureLists(lectureId),
      { limit: params.limit, offset: params.offset },
    ] as const,
  details: () => [...noteKeys.all, 'detail'] as const,
  detail: (noteId: string) => [...noteKeys.details(), noteId] as const,
};

/** Retry once for network and server faults, never for client errors. */
export function shouldRetryNoteRequest(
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

interface UseLectureNotesQueryOptions {
  lectureId: string;
  params: NoteListParams;
  enabled?: boolean;
}

export function useLectureNotesQuery({
  lectureId,
  params,
  enabled = true,
}: UseLectureNotesQueryOptions) {
  return useQuery<LectureNoteListData>({
    queryKey: noteKeys.list(lectureId, params),
    queryFn: ({ signal }) => listLectureNotes(lectureId, params, signal),
    enabled: Boolean(lectureId) && enabled,
    placeholderData: keepPreviousData,
    staleTime: NOTES_LIST_STALE_TIME_MS,
    retry: shouldRetryNoteRequest,
    retryDelay: 300,
  });
}

interface UseNoteDetailQueryOptions {
  noteId: string;
  enabled?: boolean;
}

export function useNoteDetailQuery({
  noteId,
  enabled = true,
}: UseNoteDetailQueryOptions) {
  return useQuery<LectureNote>({
    queryKey: noteKeys.detail(noteId),
    queryFn: ({ signal }) => getLectureNote(noteId, signal),
    enabled: Boolean(noteId) && enabled,
    staleTime: NOTE_DETAIL_STALE_TIME_MS,
    retry: shouldRetryNoteRequest,
    retryDelay: 300,
  });
}

export interface GenerateLectureNotesVariables {
  lectureId: string;
  subjectId: string;
  include_definitions?: boolean;
}

export function useGenerateLectureNotesMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      lectureId,
      include_definitions,
    }: GenerateLectureNotesVariables) =>
      generateLectureNotes(
        lectureId,
        typeof include_definitions === 'boolean'
          ? { include_definitions }
          : {},
      ),
    retry: 0,
    onSuccess: (result, { lectureId, subjectId }) => {
      // HTTP 202 means queued, not complete. Reuse the shared processing
      // cache and polling query so the workspace continues the same lifecycle.
      const queuedProcessing: LectureProcessing = {
        lecture_id: result.lecture_id,
        processing_status: 'queued' as LectureProcessingStatus,
        processing_stage: 'queued',
        processing_attempt: 0,
        processing_updated_at: null,
        error: null,
      };

      syncLectureProcessingCache(
        queryClient,
        result.lecture_id,
        subjectId,
        queuedProcessing,
      );

      void queryClient.invalidateQueries({
        queryKey: lectureKeys.processing(lectureId),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.detail(lectureId),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(subjectId),
      });
    },
    onError: (error, { lectureId, subjectId }) => {
      if (
        isApiError(error) &&
        (error.code === 'transcript_not_ready' ||
          error.code === 'processing_in_progress' ||
          error.status === 404 ||
          error.status === 409)
      ) {
        void queryClient.invalidateQueries({
          queryKey: lectureKeys.processing(lectureId),
        });
        void queryClient.invalidateQueries({
          queryKey: lectureKeys.detail(lectureId),
        });
        void queryClient.invalidateQueries({
          queryKey: lectureKeys.subjectLists(subjectId),
        });
      }
    },
  });
}
