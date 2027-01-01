import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import type { LectureTranscript } from '../types';
import {
  getLectureTranscript,
  parseLectureTranscript,
} from './transcriptService';

const lectureId = '44444444-4444-4444-8444-444444444444';

const transcript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: lectureId,
  language: 'en',
  text: 'Cells are the basic units of life. They contain specialized structures.',
  segments: [
    {
      start_seconds: 0,
      end_seconds: 3.2,
      text: 'Cells are the basic units of life.',
    },
    {
      start_seconds: 3.2,
      end_seconds: 6.4,
      text: 'They contain specialized structures.',
    },
  ],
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
        request_id: 'req_transcript',
      },
    },
    status,
  );
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('lecture transcript API requests', () => {
  it('fetches the transcript with bearer auth and an abort signal', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: transcript }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const controller = new AbortController();

    const result = await getLectureTranscript(lectureId, controller.signal);

    expect(result).toEqual(transcript);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/lectures/${lectureId}/transcript`);
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(init.signal).toBe(controller.signal);
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
  });

  it('parses the real backend transcript schema including all languages', () => {
    expect(parseLectureTranscript(transcript)).toEqual(transcript);
    expect(
      parseLectureTranscript({ ...transcript, language: 'hi' }).language,
    ).toBe('hi');
    expect(
      parseLectureTranscript({ ...transcript, language: 'as' }).language,
    ).toBe('as');
    expect(
      parseLectureTranscript({ ...transcript, language: null }).language,
    ).toBeNull();
  });

  it('uses safe fallbacks when optional language or segments metadata is absent', () => {
    const { language: _language, segments: _segments, ...base } = transcript;

    expect(parseLectureTranscript(base)).toEqual({
      ...base,
      language: null,
      segments: [],
    });
    expect(
      parseLectureTranscript({ ...transcript, segments: null }).segments,
    ).toEqual([]);
  });

  it('rejects malformed transcript responses and invalid segments', () => {
    expect(() => parseLectureTranscript(null)).toThrow(
      /invalid transcript/,
    );
    expect(() =>
      parseLectureTranscript({ ...transcript, text: 123 }),
    ).toThrow(/invalid transcript/);
    expect(() =>
      parseLectureTranscript({ ...transcript, language: 42 }),
    ).toThrow(/invalid transcript language/);
    expect(() =>
      parseLectureTranscript({ ...transcript, segments: 'not-a-list' }),
    ).toThrow(/invalid transcript segments/);
    expect(() =>
      parseLectureTranscript({
        ...transcript,
        segments: [
          { start_seconds: '0', end_seconds: 1, text: 'Broken' },
        ],
      }),
    ).toThrow(/invalid transcript segment/);
    expect(() =>
      parseLectureTranscript({
        ...transcript,
        segments: [{ start_seconds: 0, end_seconds: 1, text: null }],
      }),
    ).toThrow(/invalid transcript segment/);
  });

  it('preserves the 409 processing-incomplete error from the backend', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            409,
            'processing_not_complete',
            'Lecture processing is not complete.',
          ),
        ),
    );
    setAccessToken('test-access-token');

    await expect(getLectureTranscript(lectureId)).rejects.toMatchObject({
      status: 409,
      code: 'processing_not_complete',
      message: 'Lecture processing is not complete.',
      requestId: 'req_transcript',
    });
  });

  it('preserves a missing transcript 404 error', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(404, 'not_found', 'Transcript not found.'),
        ),
    );
    setAccessToken('test-access-token');

    await expect(getLectureTranscript(lectureId)).rejects.toMatchObject({
      status: 404,
      code: 'not_found',
      message: 'Transcript not found.',
    });
  });
});
