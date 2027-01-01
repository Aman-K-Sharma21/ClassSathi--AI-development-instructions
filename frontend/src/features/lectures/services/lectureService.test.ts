import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import {
  createLecture,
  deleteLecture,
  getLecture,
  listLectures,
  updateLecture,
} from './lectureService';
import type { Lecture } from '../types';

const subjectId = '11111111-1111-4111-8111-111111111111';

const lecture: Lecture = {
  id: '44444444-4444-4444-8444-444444444444',
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: '2026-12-23T09:00:00.000Z',
  processing_status: 'awaiting_upload',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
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
        request_id: 'req_test',
      },
    },
    status,
  );
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('lecture API requests', () => {
  it('lists lectures with pagination, bearer auth and an abort signal', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [lecture],
          pagination: { limit: 9, offset: 18, total: 22 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const controller = new AbortController();
    const result = await listLectures(
      subjectId,
      { limit: 9, offset: 18 },
      controller.signal,
    );

    expect(result.items).toEqual([lecture]);
    expect(result.pagination).toEqual({
      limit: 9,
      offset: 18,
      total: 22,
    });

    const [url, init] = fetchMock.mock.calls[0] as [
      string,
      RequestInit,
    ];
    const headers = new Headers(init.headers);

    expect(url).toBe(
      `${API_BASE_URL}/subjects/${subjectId}/lectures?limit=9&offset=18`,
    );
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(init.signal).toBe(controller.signal);
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
  });

  it('loads one lecture by id', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: lecture }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await getLecture(lecture.id);

    expect(result).toEqual(lecture);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];

    expect(url).toBe(`${API_BASE_URL}/lectures/${lecture.id}`);
    expect(init.method).toBe('GET');
    expect(
      new Headers(init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
  });

  it('creates a lecture with title, description and UTC recording time', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: lecture }, 201));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const input = {
      title: 'Cell structure',
      description: 'Week 1 overview',
      recorded_at: '2026-12-23T09:00:00.000Z',
    };
    const result = await createLecture(subjectId, input);

    expect(result).toEqual(lecture);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/subjects/${subjectId}/lectures`);
    expect(init.method).toBe('POST');
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(init.body))).toEqual(input);
  });

  it('updates only the supplied lecture fields', async () => {
    const updated = { ...lecture, title: 'Cell structure and function' };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: updated }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const changes = { title: 'Cell structure and function' };
    const result = await updateLecture(lecture.id, changes);

    expect(result).toEqual(updated);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/lectures/${lecture.id}`);
    expect(init.method).toBe('PATCH');
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(JSON.parse(String(init.body))).toEqual(changes);
    expect(Object.keys(JSON.parse(String(init.body)))).toEqual(['title']);
  });

  it('sends explicit null values when clearing optional lecture fields', async () => {
    const cleared = {
      ...lecture,
      description: null,
      recorded_at: null,
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: cleared }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await updateLecture(lecture.id, {
      description: null,
      recorded_at: null,
    });

    expect(result).toEqual(cleared);

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      description: null,
      recorded_at: null,
    });
  });

  it('deletes a lecture and handles the 204 response with no body', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await deleteLecture(lecture.id);

    expect(result).toBeUndefined();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/lectures/${lecture.id}`);
    expect(init.method).toBe('DELETE');
    expect(init.body).toBeUndefined();
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
  });

  it('surfaces the active-processing conflict from an update', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            409,
            'lecture_processing',
            'Lecture metadata cannot be changed during active processing.',
          ),
        ),
    );
    setAccessToken('test-access-token');

    await expect(
      updateLecture(lecture.id, { title: 'Changed' }),
    ).rejects.toMatchObject({
      status: 409,
      code: 'lecture_processing',
      message:
        'Lecture metadata cannot be changed during active processing.',
    });
  });

  it('surfaces storage cleanup errors when deleting a lecture', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            503,
            'storage_unavailable',
            'Lecture audio cleanup is temporarily unavailable.',
          ),
        ),
    );
    setAccessToken('test-access-token');

    await expect(deleteLecture(lecture.id)).rejects.toMatchObject({
      status: 503,
      code: 'storage_unavailable',
      message: 'Lecture audio cleanup is temporarily unavailable.',
    });
  });
});
