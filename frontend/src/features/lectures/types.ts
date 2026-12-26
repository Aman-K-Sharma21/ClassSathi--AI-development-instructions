import type { ISODateTime, UUID } from '../../types/common';

/**
 * Documented lecture processing states from docs/api-contract.md Section 5.
 */
export type ProcessingStatusValue =
  | 'awaiting_upload'
  | 'queued'
  | 'transcribing'
  | 'generating_notes'
  | 'indexing'
  | 'ready'
  | 'failed';

export interface Lecture {
  id: UUID;
  subject_id: UUID;
  title: string;
  description: string | null;
  recorded_at: ISODateTime | null;
  processing_status: ProcessingStatusValue;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface CreateLecturePayload {
  title: string;
  description?: string | null;
  recorded_at?: ISODateTime | null;
}

export interface UpdateLecturePayload {
  title?: string;
  description?: string | null;
  recorded_at?: ISODateTime | null;
}

export interface LectureUploadAcceptedData {
  lecture_id: UUID;
  processing_status: ProcessingStatusValue;
  processing_stage: string;
  processing_attempt: number;
  status_url: string;
}

export interface LectureProcessingError {
  code: string;
  message: string;
}

export interface LectureProcessingState {
  lecture_id: UUID;
  processing_status: ProcessingStatusValue;
  processing_stage: string;
  processing_attempt: number;
  processing_updated_at: ISODateTime;
  error: LectureProcessingError | null;
}

export interface TranscriptSegment {
  start_seconds: number;
  end_seconds: number;
  text: string;
}

export interface LectureTranscript {
  id: UUID;
  lecture_id: UUID;
  language: string;
  text: string;
  segments: TranscriptSegment[];
  created_at: ISODateTime;
}
