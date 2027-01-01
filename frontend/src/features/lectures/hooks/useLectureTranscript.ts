import { useQuery } from '@tanstack/react-query';
import { getLectureTranscript } from '../services/transcriptService';
import { TRANSCRIPT_STALE_TIME_MS } from '../lib/transcript';
import type { LectureTranscript } from '../types';
import { lectureKeys, shouldRetryLectureRequest } from './useLectures';

interface UseLectureTranscriptQueryOptions {
  lectureId: string;
  enabled: boolean;
}

export function useLectureTranscriptQuery({
  lectureId,
  enabled,
}: UseLectureTranscriptQueryOptions) {
  return useQuery<LectureTranscript>({
    queryKey: lectureKeys.transcript(lectureId),
    queryFn: ({ signal }) => getLectureTranscript(lectureId, signal),
    enabled: Boolean(lectureId) && enabled,
    staleTime: TRANSCRIPT_STALE_TIME_MS,
    retry: shouldRetryLectureRequest,
    retryDelay: 300,
  });
}
