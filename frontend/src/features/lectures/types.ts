import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export type LectureProcessingStatus =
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
  processing_status: LectureProcessingStatus;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface LectureListParams {
  limit: number;
  offset: number;
}

export interface LectureListData {
  items: Lecture[];
  pagination: PaginationMeta;
}

export interface CreateLectureInput {
  title: string;
  description?: string | null;
  recorded_at?: ISODateTime | null;
}

export interface UpdateLectureInput {
  title?: string;
  description?: string | null;
  recorded_at?: ISODateTime | null;
}

export type LectureAudioLanguage = 'en' | 'hi' | 'as';

export interface LectureAudioMetadata {
  display_name: string;
  content_type: string;
  size_bytes: number;
  duration_seconds: number | null;
  uploaded_at: ISODateTime;
}

export interface LectureAudioUploadResult {
  lecture_id: UUID;
  audio: LectureAudioMetadata;
  processing_status: 'queued';
  processing_stage: string;
  processing_attempt: number;
  status_url: string;
}

export interface UploadLectureAudioInput {
  file: File;
  language: LectureAudioLanguage | null;
}

export interface LectureProcessingError {
  code: 'processing_failed';
  message: string;
}

export interface LectureProcessing {
  lecture_id: UUID;
  processing_status: LectureProcessingStatus;
  processing_stage: string | null;
  processing_attempt: number;
  processing_updated_at: ISODateTime | null;
  error: LectureProcessingError | null;
}

export interface LectureTranscriptSegment {
  start_seconds: number;
  end_seconds: number;
  text: string;
}

export interface LectureTranscript {
  id: UUID;
  lecture_id: UUID;
  language: string | null;
  text: string;
  segments: LectureTranscriptSegment[];
  created_at: ISODateTime;
}
