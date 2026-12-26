import type { ISODateTime, UUID } from '../../types/common';

/**
 * Notes entities matching docs/api-contract.md Section 6.
 */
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

export interface GenerateNotesPayload {
  include_definitions: boolean;
}

export interface GenerateNotesAcceptedData {
  lecture_id: UUID;
  status: string;
  status_url: string;
}
