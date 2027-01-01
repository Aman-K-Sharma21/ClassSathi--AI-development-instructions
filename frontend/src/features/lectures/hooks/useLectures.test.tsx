import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { subjectKeys } from '@/features/subjects/hooks/useSubjects';
import { setAccessToken } from '@/services/apiClient';
import {
  lectureKeys,
  useCreateLectureMutation,
  useDeleteLectureMutation,
  useUpdateLectureMutation,
} from './useLectures';
import type { Lecture } from '../types';

const subjectId = '11111111-1111-4111-8111-111111111111';

const lecture: Lecture = {
  id: '44444444-4444-4444-8444-444444444444',
  subject_id: subjectId,
  title: 'Cell structure',
  description: null,
  recorded_at: null,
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

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
}

function createWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        {children}
      </QueryClientProvider>
    );
  };
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('lecture mutation cache behaviour', () => {
  it('stores the created lecture and invalidates lecture and subject queries', async () => {
    const created = { ...lecture, title: 'Cell structure' };
    const queryClient = createTestQueryClient();
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: created }, 201));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const { result } = renderHook(() => useCreateLectureMutation(), {
      wrapper: createWrapper(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({
        subjectId,
        input: { title: 'Cell structure' },
      });
    });

    expect(queryClient.getQueryData(lectureKeys.detail(created.id))).toEqual(
      created,
    );
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: subjectKeys.detail(subjectId),
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('stores the updated lecture and invalidates the list and subject queries', async () => {
    const updated = { ...lecture, title: 'Cell structure and function' };
    const queryClient = createTestQueryClient();
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: updated }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const { result } = renderHook(() => useUpdateLectureMutation(), {
      wrapper: createWrapper(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({
        lectureId: lecture.id,
        changes: { title: 'Cell structure and function' },
      });
    });

    expect(queryClient.getQueryData(lectureKeys.detail(lecture.id))).toEqual(
      updated,
    );
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: subjectKeys.detail(subjectId),
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('removes the deleted lecture detail and invalidates the list and subject queries', async () => {
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(lectureKeys.detail(lecture.id), lecture);
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const { result } = renderHook(() => useDeleteLectureMutation(), {
      wrapper: createWrapper(queryClient),
    });

    await act(async () => {
      await result.current.mutateAsync({
        lectureId: lecture.id,
        subjectId,
      });
    });

    expect(
      queryClient.getQueryData(lectureKeys.detail(lecture.id)),
    ).toBeUndefined();
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: subjectKeys.detail(subjectId),
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does not retry a failed create mutation', async () => {
    const queryClient = createTestQueryClient();
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        errorResponse(500, 'internal_error', 'The lecture operation failed.'),
      );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const { result } = renderHook(() => useCreateLectureMutation(), {
      wrapper: createWrapper(queryClient),
    });

    let caught: unknown;
    await act(async () => {
      try {
        await result.current.mutateAsync({
          subjectId,
          input: { title: 'Cell structure' },
        });
      } catch (error) {
        caught = error;
      }
    });

    expect(caught).toMatchObject({
      status: 500,
      code: 'internal_error',
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
