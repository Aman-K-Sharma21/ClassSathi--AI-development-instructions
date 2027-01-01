import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import { isExpectedNoteStatusUrl } from '../lib/notes';
import type {
  GenerateLectureNotesInput,
  LectureNote,
  LectureNoteListData,
  LectureNotesGenerationAccepted,
  NoteDefinition,
  NoteListParams,
  NoteSourceRef,
} from '../types';

function notesPath(lectureId: string, suffix = ''): string {
  return `/lectures/${encodeURIComponent(lectureId)}/notes${suffix}`;
}

function noteDetailPath(noteId: string): string {
  return `/notes/${encodeURIComponent(noteId)}`;
}

function parseDefinition(value: unknown): NoteDefinition {
  if (
    !isRecord(value) ||
    typeof value.term !== 'string' ||
    typeof value.definition !== 'string'
  ) {
    throw new Error('The server returned an invalid note definition.');
  }

  return { term: value.term, definition: value.definition };
}

function parseSourceRef(value: unknown): NoteSourceRef {
  if (
    !isRecord(value) ||
    typeof value.start_seconds !== 'number' ||
    !Number.isFinite(value.start_seconds) ||
    value.start_seconds < 0 ||
    typeof value.end_seconds !== 'number' ||
    !Number.isFinite(value.end_seconds) ||
    value.end_seconds <= value.start_seconds
  ) {
    throw new Error('The server returned an invalid note source reference.');
  }

  return {
    start_seconds: value.start_seconds,
    end_seconds: value.end_seconds,
  };
}

/** Validate the backend NoteResponse schema before it enters the cache. */
export function parseLectureNote(payload: unknown): LectureNote {
  if (
    !isRecord(payload) ||
    typeof payload.id !== 'string' ||
    typeof payload.lecture_id !== 'string' ||
    typeof payload.summary !== 'string' ||
    typeof payload.created_at !== 'string' ||
    !Array.isArray(payload.key_points) ||
    !payload.key_points.every((item) => typeof item === 'string') ||
    !Array.isArray(payload.definitions) ||
    !Array.isArray(payload.source_refs)
  ) {
    throw new Error('The server returned an invalid note.');
  }

  return {
    id: payload.id,
    lecture_id: payload.lecture_id,
    summary: payload.summary,
    key_points: payload.key_points as string[],
    definitions: payload.definitions.map(parseDefinition),
    source_refs: payload.source_refs.map(parseSourceRef),
    created_at: payload.created_at,
  };
}

/** Validate the backend NoteListResponse data envelope. */
export function parseLectureNoteListData(
  payload: unknown,
): LectureNoteListData {
  if (!isRecord(payload) || !Array.isArray(payload.items)) {
    throw new Error('The server returned an invalid note list.');
  }

  const pagination = payload.pagination;

  if (
    !isRecord(pagination) ||
    typeof pagination.limit !== 'number' ||
    !Number.isInteger(pagination.limit) ||
    pagination.limit < 1 ||
    typeof pagination.offset !== 'number' ||
    !Number.isInteger(pagination.offset) ||
    pagination.offset < 0 ||
    typeof pagination.total !== 'number' ||
    !Number.isInteger(pagination.total) ||
    pagination.total < 0
  ) {
    throw new Error('The server returned invalid note pagination.');
  }

  return {
    items: payload.items.map(parseLectureNote),
    pagination: {
      limit: pagination.limit,
      offset: pagination.offset,
      total: pagination.total,
    },
  };
}

/** Validate the 202 notes-generation response and its status URL path. */
export function parseLectureNotesGenerationAccepted(
  payload: unknown,
  lectureId: string,
): LectureNotesGenerationAccepted {
  if (
    !isRecord(payload) ||
    payload.lecture_id !== lectureId ||
    payload.status !== 'queued' ||
    typeof payload.status_url !== 'string' ||
    !isExpectedNoteStatusUrl(payload.status_url, lectureId)
  ) {
    throw new Error('The server returned an invalid notes generation response.');
  }

  return {
    lecture_id: payload.lecture_id,
    status: 'queued',
    status_url: payload.status_url,
  };
}

export async function listLectureNotes(
  lectureId: string,
  params: NoteListParams,
  signal?: AbortSignal,
): Promise<LectureNoteListData> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    notesPath(lectureId),
    {
      query: { limit: params.limit, offset: params.offset },
      signal,
    },
  );

  return parseLectureNoteListData(response.data);
}

export async function getLectureNote(
  noteId: string,
  signal?: AbortSignal,
): Promise<LectureNote> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    noteDetailPath(noteId),
    { signal },
  );

  return parseLectureNote(response.data);
}

export async function generateLectureNotes(
  lectureId: string,
  input: GenerateLectureNotesInput = {},
): Promise<LectureNotesGenerationAccepted> {
  const body =
    typeof input.include_definitions === 'boolean'
      ? { include_definitions: input.include_definitions }
      : undefined;
  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    notesPath(lectureId, '/generate'),
    body,
  );

  return parseLectureNotesGenerationAccepted(response.data, lectureId);
}
