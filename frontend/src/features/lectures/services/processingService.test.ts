import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  setAccessToken,
} from '@/services/apiClient';
import type { LectureProcessing } from '../types';
import {
  getLectureProcessing,
  parseLectureProcessing,
  retryLectureProcessing,
} from './processingService';

const lectureId = '44444444-4444-4444-8444-444444444444';

const processing: LectureProcessing = {
  lecture_id: lectureId,
  processing_status: 'queued',
  processing_stage: 'queued',
  processing_attempt: 0,
  processing_updated_at: '2026-12-28T12:00:00Z',
  error: null,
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
        request_id: 'req_processing',
      },
    },
    status,
  );
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('lecture processing API requests', () => {
  it('fetches processing status with bearer auth and an abort signal', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: processing }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const controller = new AbortController();

    const result = await getLectureProcessing(lectureId, controller.signal);

    expect(result).toEqual(processing);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/lectures/${lectureId}/processing`);
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(init.signal).toBe(controller.signal);
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
  });

  it('parses the documented processing response including failure details', () => {
    expect(
      parseLectureProcessing({
        lecture_id: lectureId,
        processing_status: 'failed',
        processing_stage: 'failed',
        processing_attempt: 3,
        processing_updated_at: '2026-12-28T12:05:00Z',
        error: { code: 'processing_failed', message: 'Lecture processing failed.' },
      }),
    ).toEqual({
      lecture_id: lectureId,
      processing_status: 'failed',
      processing_stage: 'failed',
      processing_attempt: 3,
      processing_updated_at: '2026-12-28T12:05:00Z',
      error: { code: 'processing_failed', message: 'Lecture processing failed.' },
    });

    expect(
      parseLectureProcessing({
        lecture_id: lectureId,
        processing_status: 'awaiting_upload',
        processing_stage: null,
        processing_attempt: 0,
        processing_updated_at: null,
        error: null,
      }),
    ).toMatchObject({
      processing_status: 'awaiting_upload',
      processing_stage: null,
      processing_updated_at: null,
    });
  });

  it.each([
    'awaiting_upload',
    'queued',
    'transcribing',
    'generating_notes',
    'indexing',
    'ready',
    'failed',
  ])('accepts the documented processing status %s', (status) => {
    expect(
      parseLectureProcessing({
        ...processing,
        processing_status: status,
        error:
          status === 'failed'
            ? { code: 'processing_failed', message: 'Lecture processing failed.' }
            : null,
      }).processing_status,
    ).toBe(status);
  });

  it('rejects malformed processing responses before caching them', () => {
    expect(() => parseLectureProcessing(null)).toThrow(
      /invalid processing status/,
    );
    expect(() =>
      parseLectureProcessing({ ...processing, processing_status: 'unknown' }),
    ).toThrow(/invalid processing status/);
    expect(() =>
      parseLectureProcessing({ ...processing, processing_attempt: -1 }),
    ).toThrow(/invalid processing status/);
    expect(() =>
      parseLectureProcessing({
        ...processing,
        processing_stage: 42,
      }),
    ).toThrow(/invalid processing status/);
    expect(() =>
      parseLectureProcessing({
        ...processing,
        error: { code: 'other', message: 'No' },
      }),
    ).toThrow(/invalid processing status/);
  });

  it('posts a retry request to the exact endpoint and parses the 202 queued response', async () => {
    const queuedRetry: LectureProcessing = {
      ...processing,
      processing_attempt: 0,
      processing_updated_at: '2026-12-28T12:10:00Z',
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: queuedRetry }, 202));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await retryLectureProcessing(lectureId);

    expect(result).toEqual(queuedRetry);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(
      `${API_BASE_URL}/lectures/${lectureId}/processing/retry`,
    );
    expect(init.method).toBe('POST');
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(init.body))).toEqual({});
  });

  it('surfaces retry conflict and storage errors from the backend', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        errorResponse(
          409,
          'processing_not_retryable',
          'This lecture cannot be retried yet.',
        ),
      )
      .mockResolvedValueOnce(
        errorResponse(
          503,
          'storage_unavailable',
          'Lecture audio storage is temporarily unavailable.',
        ),
      );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    await expect(retryLectureProcessing(lectureId)).rejects.toMatchObject({
      status: 409,
      code: 'processing_not_retryable',
      requestId: 'req_processing',
    });
    await expect(retryLectureProcessing(lectureId)).rejects.toMatchObject({
      status: 503,
      code: 'storage_unavailable',
    });
  });
});
