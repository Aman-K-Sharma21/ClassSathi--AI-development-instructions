import {
  useEffect,
  useRef,
  useSyncExternalStore,
} from 'react';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import {
  getLectureProcessing,
  retryLectureProcessing,
} from '../services/processingService';
import {
  getProcessingPollDelay,
  isTerminalProcessingStatus,
} from '../lib/processing';
import type {
  Lecture,
  LectureListData,
  LectureProcessing,
  LectureProcessingStatus,
} from '../types';
import { lectureKeys } from './useLectures';

function subscribeToVisibility(callback: () => void): () => void {
  document.addEventListener('visibilitychange', callback);
  return () => {
    document.removeEventListener('visibilitychange', callback);
  };
}

function getDocumentVisibility(): DocumentVisibilityState {
  return typeof document === 'undefined' ? 'visible' : document.visibilityState;
}

function getServerVisibility(): DocumentVisibilityState {
  return 'visible';
}

export function usePageVisible(): boolean {
  return (
    useSyncExternalStore(
      subscribeToVisibility,
      getDocumentVisibility,
      getServerVisibility,
    ) === 'visible'
  );
}

function updateCachedLectureStatus(
  queryClient: QueryClient,
  lectureId: string,
  subjectId: string,
  status: LectureProcessingStatus,
) {
  queryClient.setQueryData<Lecture>(
    lectureKeys.detail(lectureId),
    (current) =>
      current ? { ...current, processing_status: status } : current,
  );

  // Never reuse an earlier recording version's transcript while processing
  // is active or pending. A failed lecture keeps the current version's saved
  // transcript readable when a later stage fails.
  if (status !== 'ready' && status !== 'failed') {
    queryClient.removeQueries({
      queryKey: lectureKeys.transcript(lectureId),
    });
  }

  if (!subjectId) {
    return;
  }

  queryClient.setQueriesData<LectureListData>(
    { queryKey: lectureKeys.subjectLists(subjectId) },
    (current) => {
      if (!current || !Array.isArray(current.items)) {
        return current;
      }

      let changed = false;
      const items = current.items.map((lecture) => {
        if (lecture.id !== lectureId || lecture.processing_status === status) {
          return lecture;
        }
        changed = true;
        return { ...lecture, processing_status: status };
      });

      return changed ? { ...current, items } : current;
    },
  );
}

export function syncLectureProcessingCache(
  queryClient: QueryClient,
  lectureId: string,
  subjectId: string,
  processing: LectureProcessing,
) {
  queryClient.setQueryData<LectureProcessing>(
    lectureKeys.processing(lectureId),
    processing,
  );
  updateCachedLectureStatus(
    queryClient,
    lectureId,
    subjectId,
    processing.processing_status,
  );
}

interface UseLectureProcessingQueryOptions {
  lectureId: string;
  subjectId: string;
  hasUploadedAudio: boolean;
}

export function useLectureProcessingQuery({
  lectureId,
  subjectId,
  hasUploadedAudio,
}: UseLectureProcessingQueryOptions) {
  const queryClient = useQueryClient();
  const isVisible = usePageVisible();
  const wasVisibleRef = useRef(isVisible);

  const query = useQuery<LectureProcessing>({
    queryKey: lectureKeys.processing(lectureId),
    queryFn: async ({ signal }) => {
      const processing = await getLectureProcessing(lectureId, signal);
      updateCachedLectureStatus(
        queryClient,
        lectureId,
        subjectId,
        processing.processing_status,
      );
      return processing;
    },
    enabled: Boolean(lectureId),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchIntervalInBackground: true,
    refetchInterval: (currentQuery) =>
      getProcessingPollDelay({
        status: currentQuery.state.data?.processing_status,
        successfulPolls: currentQuery.state.dataUpdateCount,
        requestFailed:
          currentQuery.state.status === 'error' ||
          currentQuery.state.error !== null,
        errorStatus:
          currentQuery.state.error && isApiError(currentQuery.state.error)
            ? currentQuery.state.error.status
            : null,
        tabHidden: !isVisible,
        hasUploadedAudio,
      }),
  });

  const status = query.data?.processing_status;

  useEffect(() => {
    const wasVisible = wasVisibleRef.current;
    wasVisibleRef.current = isVisible;

    if (
      isVisible &&
      !wasVisible &&
      status &&
      !isTerminalProcessingStatus(status)
    ) {
      void query.refetch();
    }
  }, [isVisible, query.refetch, status]);

  return query;
}

export interface RetryLectureProcessingVariables {
  lectureId: string;
  subjectId: string;
}

export function useRetryLectureProcessingMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ lectureId }: RetryLectureProcessingVariables) =>
      retryLectureProcessing(lectureId),
    retry: 0,
    onSuccess: (processing, { lectureId, subjectId }) => {
      syncLectureProcessingCache(
        queryClient,
        lectureId,
        subjectId,
        processing,
      );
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
        (error.code === 'processing_not_retryable' || error.status === 404)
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
