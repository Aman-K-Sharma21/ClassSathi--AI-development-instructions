import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export interface NoteDefinition {
  term: string;
  definition: string;
}

export interface NoteSourceRef {
  start_seconds: number;
  end_seconds: number;
}

export interface LectureNote {
  id: UUID;
  lecture_id: UUID;
  summary: string;
  key_points: string[];
  definitions: NoteDefinition[];
  source_refs: NoteSourceRef[];
  created_at: ISODateTime;
}

export interface NoteListParams {
  limit: number;
  offset: number;
}

export interface LectureNoteListData {
  items: LectureNote[];
  pagination: PaginationMeta;
}

export interface GenerateLectureNotesInput {
  include_definitions?: boolean;
}

export interface LectureNotesGenerationAccepted {
  lecture_id: UUID;
  status: 'queued';
  status_url: string;
}
