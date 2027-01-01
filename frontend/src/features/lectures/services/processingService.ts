import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  LectureProcessing,
  LectureProcessingStatus,
} from '../types';

const PROCESSING_STATUSES: readonly LectureProcessingStatus[] = [
  'awaiting_upload',
  'queued',
  'transcribing',
  'generating_notes',
  'indexing',
  'ready',
  'failed',
];

function processingPath(lectureId: string, suffix = ''): string {
  return `/lectures/${encodeURIComponent(lectureId)}/processing${suffix}`;
}

function isProcessingStatus(value: unknown): value is LectureProcessingStatus {
  return (
    typeof value === 'string' &&
    PROCESSING_STATUSES.includes(value as LectureProcessingStatus)
  );
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0;
}

/** Validate the processing status payload before it enters the query cache. */
export function parseLectureProcessing(payload: unknown): LectureProcessing {
  if (!isRecord(payload)) {
    throw new Error('The server returned an invalid processing status.');
  }

  const error = payload.error;

  if (
    typeof payload.lecture_id !== 'string' ||
    !isProcessingStatus(payload.processing_status) ||
    !isNullableString(payload.processing_stage) ||
    !isNonNegativeInteger(payload.processing_attempt) ||
    !isNullableString(payload.processing_updated_at) ||
    !(
      error === null ||
      error === undefined ||
      (isRecord(error) &&
        error.code === 'processing_failed' &&
        typeof error.message === 'string')
    )
  ) {
    throw new Error('The server returned an invalid processing status.');
  }

  return {
    lecture_id: payload.lecture_id,
    processing_status: payload.processing_status,
    processing_stage: payload.processing_stage,
    processing_attempt: payload.processing_attempt,
    processing_updated_at: payload.processing_updated_at,
    error:
      error === null || error === undefined
        ? null
        : { code: 'processing_failed', message: error.message as string },
  };
}

export async function getLectureProcessing(
  lectureId: string,
  signal?: AbortSignal,
): Promise<LectureProcessing> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    processingPath(lectureId),
    { signal },
  );

  return parseLectureProcessing(response.data);
}

export async function retryLectureProcessing(
  lectureId: string,
): Promise<LectureProcessing> {
  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    processingPath(lectureId, '/retry'),
    {},
  );

  return parseLectureProcessing(response.data);
}
