import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  setAccessToken,
} from '@/services/apiClient';
import {
  createSubject,
  deleteSubject,
  getSubject,
  listSubjects,
  updateSubject,
} from './subjectService';
import type { Subject } from '../types';

const subject: Subject = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Biology',
  description: 'Cell biology',
  color: '#14B8A6',
  created_at: '2026-12-24T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(status: number, code: string, message: string): Response {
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

describe('subject API requests', () => {
  it('lists subjects with pagination query parameters and the bearer token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [subject],
          pagination: { limit: 9, offset: 9, total: 21 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listSubjects({ limit: 9, offset: 9 });

    expect(result.items).toEqual([subject]);
    expect(result.pagination).toEqual({ limit: 9, offset: 9, total: 21 });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/subjects?limit=9&offset=9`);
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(headers.get('X-CSRF-Token')).toBeNull();
  });

  it('loads one subject by id', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: subject }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await getSubject(subject.id);

    expect(result).toEqual(subject);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];

    expect(url).toBe(`${API_BASE_URL}/subjects/${subject.id}`);
    expect(init.method).toBe('GET');
  });

  it('creates a subject with JSON fields', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: subject }, 201));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const input = {
      name: 'Biology',
      description: 'Cell biology',
      color: '#14B8A6',
    };
    const result = await createSubject(input);

    expect(result).toEqual(subject);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/subjects`);
    expect(init.method).toBe('POST');
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(init.body))).toEqual(input);
  });

  it('updates only the supplied subject fields', async () => {
    const updated = { ...subject, name: 'Cell Biology' };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: updated }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const changes = { name: 'Cell Biology' };
    const result = await updateSubject(subject.id, changes);

    expect(result).toEqual(updated);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/subjects/${subject.id}`);
    expect(init.method).toBe('PATCH');
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
    expect(JSON.parse(String(init.body))).toEqual(changes);
    expect(Object.keys(JSON.parse(String(init.body)))).toEqual(['name']);
  });

  it('sends explicit null values when clearing description or colour', async () => {
    const cleared = { ...subject, description: null, color: null };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: cleared }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await updateSubject(subject.id, {
      description: null,
      color: null,
    });

    expect(result).toEqual(cleared);

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toEqual({
      description: null,
      color: null,
    });
  });

  it('deletes a subject and handles the 204 response with no body', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await deleteSubject(subject.id);

    expect(result).toBeUndefined();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/subjects/${subject.id}`);
    expect(init.method).toBe('DELETE');
    expect(init.body).toBeUndefined();
    expect(headers.get('Authorization')).toBe('Bearer test-access-token');
  });

  it('surfaces subject conflict errors from the backend', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            409,
            'subject_name_conflict',
            'A subject with this name already exists.',
          ),
        ),
    );
    setAccessToken('test-access-token');

    await expect(createSubject({ name: 'Biology' })).rejects.toMatchObject({
      status: 409,
      code: 'subject_name_conflict',
      message: 'A subject with this name already exists.',
    });
  });

  it('surfaces storage cleanup errors when deleting a subject', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            503,
            'storage_unavailable',
            'Subject audio cleanup is temporarily unavailable.',
          ),
        ),
    );
    setAccessToken('test-access-token');

    await expect(deleteSubject(subject.id)).rejects.toMatchObject({
      status: 503,
      code: 'storage_unavailable',
      message: 'Subject audio cleanup is temporarily unavailable.',
    });
  });
});
