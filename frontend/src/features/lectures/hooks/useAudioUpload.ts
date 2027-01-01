import { useMutation, useQueryClient } from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import type { UploadProgressHandler } from '@/services/apiClient';
import { isUploadAbortError } from '../lib/audioValidation';
import { uploadLectureAudio } from '../services/audioUploadService';
import type { Lecture, LectureAudioLanguage } from '../types';
import { lectureKeys } from './useLectures';
import { syncLectureProcessingCache } from './useLectureProcessing';

export interface UploadLectureAudioVariables {
  lectureId: string;
  subjectId: string;
  file: File;
  language: LectureAudioLanguage | null;
  signal?: AbortSignal;
  onProgress?: UploadProgressHandler;
}

export function useUploadLectureAudioMutation() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      lectureId,
      file,
      language,
      signal,
      onProgress,
    }: UploadLectureAudioVariables) =>
      uploadLectureAudio(lectureId, { file, language }, { signal, onProgress }),
    retry: 0,
    onSuccess: (result, variables) => {
      queryClient.setQueryData<Lecture>(
        lectureKeys.detail(result.lecture_id),
        (current) =>
          current
            ? {
                ...current,
                processing_status: result.processing_status,
                updated_at: result.audio.uploaded_at,
              }
            : current,
      );
      syncLectureProcessingCache(
        queryClient,
        result.lecture_id,
        variables.subjectId,
        {
          lecture_id: result.lecture_id,
          processing_status: result.processing_status,
          processing_stage: result.processing_stage,
          processing_attempt: result.processing_attempt,
          processing_updated_at: result.audio.uploaded_at,
          error: null,
        },
      );
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.detail(result.lecture_id),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.processing(result.lecture_id),
      });
      void queryClient.invalidateQueries({
        queryKey: lectureKeys.subjectLists(variables.subjectId),
      });
    },
    onError: (error, variables) => {
      const shouldRefresh =
        isUploadAbortError(error) ||
        (isApiError(error) &&
          (error.status === 0 || error.code === 'processing_in_progress'));

      if (shouldRefresh) {
        void queryClient.invalidateQueries({
          queryKey: lectureKeys.detail(variables.lectureId),
        });
        void queryClient.invalidateQueries({
          queryKey: lectureKeys.subjectLists(variables.subjectId),
        });
      }
    },
  });
}
