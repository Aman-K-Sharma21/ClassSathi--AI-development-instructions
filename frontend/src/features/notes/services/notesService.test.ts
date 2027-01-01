import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import type { LectureNote } from '../types';
import {
  generateLectureNotes,
  getLectureNote,
  listLectureNotes,
  parseLectureNote,
  parseLectureNoteListData,
  parseLectureNotesGenerationAccepted,
} from './notesService';

const lectureId = '44444444-4444-4444-8444-444444444444';
const noteId = '66666666-6666-4666-8666-666666666666';

const note: LectureNote = {
  id: noteId,
  lecture_id: lectureId,
  summary: 'Cells are the basic units of life.',
  key_points: ['Cells contain specialized structures.', 'Cells need energy.'],
  definitions: [{ term: 'cell', definition: 'The basic unit of life.' }],
  source_refs: [{ start_seconds: 0, end_seconds: 3.2 }],
  created_at: '2026-12-28T12:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(
  status: number,
  code: string,
  message: string,
): Response {
  return jsonResponse(
    {
      error: {
        code,
        message,
        details: null,
        request_id: 'req_notes',
      },
    },
    status,
  );
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('lecture notes API requests', () => {
  it('lists notes with limit, offset, bearer auth and an abort signal', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [note],
          pagination: { limit: 5, offset: 10, total: 12 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const controller = new AbortController();

    const result = await listLectureNotes(
      lectureId,
      { limit: 5, offset: 10 },
      controller.signal,
    );

    expect(result).toEqual({
      items: [note],
      pagination: { limit: 5, offset: 10, total: 12 },
    });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const parsed = new URL(url);
    expect(parsed.origin + parsed.pathname).toBe(
      `${API_BASE_URL}/lectures/${lectureId}/notes`,
    );
    expect(parsed.searchParams.get('limit')).toBe('5');
    expect(parsed.searchParams.get('offset')).toBe('10');
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(init.signal).toBe(controller.signal);
    expect(new Headers(init.headers).get('Authorization')).toBe(
      'Bearer test-access-token',
    );
  });

  it('fetches one note detail by id with bearer auth and an abort signal', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: note }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const controller = new AbortController();

    const result = await getLectureNote(noteId, controller.signal);

    expect(result).toEqual(note);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE_URL}/notes/${noteId}`);
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(init.signal).toBe(controller.signal);
    expect(new Headers(init.headers).get('Authorization')).toBe(
      'Bearer test-access-token',
    );
  });

  it('generates notes with definitions enabled and accepts a 202 queued response', async () => {
    const accepted = {
      lecture_id: lectureId,
      status: 'queued',
      status_url: `/api/v1/lectures/${lectureId}/processing`,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: accepted }, 202),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await generateLectureNotes(lectureId, {
      include_definitions: true,
    });

    expect(result).toEqual(accepted);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(
      `${API_BASE_URL}/lectures/${lectureId}/notes/generate`,
    );
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({
      include_definitions: true,
    });
    expect(new Headers(init.headers).get('Authorization')).toBe(
      'Bearer test-access-token',
    );
  });

  it('generates notes with definitions disabled and with optional fields omitted', async () => {
    const accepted = {
      lecture_id: lectureId,
      status: 'queued',
      status_url: `/api/v1/lectures/${lectureId}/processing`,
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ data: accepted }, 202))
      .mockResolvedValueOnce(jsonResponse({ data: accepted }, 202));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    await generateLectureNotes(lectureId, { include_definitions: false });
    await generateLectureNotes(lectureId);

    const firstInit = fetchMock.mock.calls[0]?.[1] as RequestInit;
    const secondInit = fetchMock.mock.calls[1]?.[1] as RequestInit;
    expect(JSON.parse(String(firstInit.body))).toEqual({
      include_definitions: false,
    });
    expect(secondInit.body).toBeUndefined();
  });

  it('rejects a generation response that points to an arbitrary or wrong status URL', async () => {
    expect(() =>
      parseLectureNotesGenerationAccepted(
        {
          lecture_id: lectureId,
          status: 'queued',
          status_url: 'https://evil.example/processing',
        },
        lectureId,
      ),
    ).toThrow(/invalid notes generation response/);

    expect(() =>
      parseLectureNotesGenerationAccepted(
        {
          lecture_id: lectureId,
          status: 'queued',
          status_url: `/api/v1/lectures/${lectureId}/notes`,
        },
        lectureId,
      ),
    ).toThrow(/invalid notes generation response/);

    expect(() =>
      parseLectureNotesGenerationAccepted(
        {
          lecture_id: lectureId,
          status: 'ready',
          status_url: `/api/v1/lectures/${lectureId}/processing`,
        },
        lectureId,
      ),
    ).toThrow(/invalid notes generation response/);
  });

  it('parses list pagination and rejects malformed note payloads', () => {
    expect(
      parseLectureNoteListData({
        items: [note],
        pagination: { limit: 5, offset: 0, total: 1 },
      }),
    ).toEqual({
      items: [note],
      pagination: { limit: 5, offset: 0, total: 1 },
    });

    expect(() => parseLectureNote(null)).toThrow(/invalid note/);
    expect(() =>
      parseLectureNote({ ...note, key_points: ['ok', 2] }),
    ).toThrow(/invalid note/);
    expect(() =>
      parseLectureNote({
        ...note,
        definitions: [{ term: 'cell', definition: null }],
      }),
    ).toThrow(/invalid note definition/);
    expect(() =>
      parseLectureNote({
        ...note,
        source_refs: [{ start_seconds: 5, end_seconds: 2 }],
      }),
    ).toThrow(/invalid note source reference/);
    expect(() =>
      parseLectureNoteListData({
        items: [note],
        pagination: { limit: 0, offset: 0, total: 1 },
      }),
    ).toThrow(/invalid note pagination/);
  });

  it('preserves backend error envelopes for notes requests', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        errorResponse(
          409,
          'transcript_not_ready',
          'A valid transcript is required before notes can be generated.',
        ),
      ),
    );
    setAccessToken('test-access-token');

    await expect(generateLectureNotes(lectureId)).rejects.toMatchObject({
      status: 409,
      code: 'transcript_not_ready',
      requestId: 'req_notes',
    });
  });
});
