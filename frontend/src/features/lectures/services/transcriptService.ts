import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  LectureTranscript,
  LectureTranscriptSegment,
} from '../types';

function transcriptPath(lectureId: string): string {
  return `/lectures/${encodeURIComponent(lectureId)}/transcript`;
}

function parseSegment(value: unknown): LectureTranscriptSegment {
  if (
    !isRecord(value) ||
    typeof value.start_seconds !== 'number' ||
    !Number.isFinite(value.start_seconds) ||
    typeof value.end_seconds !== 'number' ||
    !Number.isFinite(value.end_seconds) ||
    typeof value.text !== 'string'
  ) {
    throw new Error('The server returned an invalid transcript segment.');
  }

  return {
    start_seconds: value.start_seconds,
    end_seconds: value.end_seconds,
    text: value.text,
  };
}

/**
 * Validate the transcript response using the backend TranscriptResponse
 * schema. Missing optional language or segments metadata uses safe fallbacks.
 */
export function parseLectureTranscript(payload: unknown): LectureTranscript {
  if (
    !isRecord(payload) ||
    typeof payload.id !== 'string' ||
    typeof payload.lecture_id !== 'string' ||
    typeof payload.text !== 'string' ||
    typeof payload.created_at !== 'string'
  ) {
    throw new Error('The server returned an invalid transcript.');
  }

  if (
    payload.language !== undefined &&
    payload.language !== null &&
    typeof payload.language !== 'string'
  ) {
    throw new Error('The server returned an invalid transcript language.');
  }

  let segments: LectureTranscriptSegment[] = [];

  if (payload.segments !== undefined && payload.segments !== null) {
    if (!Array.isArray(payload.segments)) {
      throw new Error('The server returned invalid transcript segments.');
    }
    segments = payload.segments.map(parseSegment);
  }

  return {
    id: payload.id,
    lecture_id: payload.lecture_id,
    language:
      typeof payload.language === 'string' ? payload.language : null,
    text: payload.text,
    segments,
    created_at: payload.created_at,
  };
}

export async function getLectureTranscript(
  lectureId: string,
  signal?: AbortSignal,
): Promise<LectureTranscript> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    transcriptPath(lectureId),
    { signal },
  );

  return parseLectureTranscript(response.data);
}
