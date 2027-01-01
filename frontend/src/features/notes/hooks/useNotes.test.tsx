import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { lectureKeys } from '@/features/lectures/hooks/useLectures';
import type { Lecture, LectureListData } from '@/features/lectures/types';
import { noteKeys, useGenerateLectureNotesMutation, useLectureNotesQuery } from './useNotes';
import type { LectureNote, LectureNoteListData } from '../types';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';
const noteId = '66666666-6666-4666-8666-666666666666';
const listParams = { limit: 5, offset: 0 };

const lecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: null,
  recorded_at: null,
  processing_status: 'ready',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-28T12:00:00Z',
};

const note: LectureNote = {
  id: noteId,
  lecture_id: lectureId,
  summary: 'Cells are the basic units of life.',
  key_points: ['Cells need energy.'],
  definitions: [],
  source_refs: [{ start_seconds: 0, end_seconds: 3 }],
  created_at: '2026-12-28T12:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function createQueryClient() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  queryClient.setQueryData(lectureKeys.detail(lectureId), lecture);
  queryClient.setQueryData<LectureListData>(
    lectureKeys.list(subjectId, { limit: 9, offset: 0 }),
    {
      items: [lecture],
      pagination: { limit: 9, offset: 0, total: 1 },
    },
  );
  return queryClient;
}

function createWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
  };
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('useLectureNotesQuery', () => {
  it('passes an abort signal and supports cancellation', async () => {
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) => {
        capturedSignal = init?.signal ?? undefined;
        return new Promise<Response>(() => {
          // Keep the request pending until cancellation.
        });
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const queryClient = createQueryClient();

    const { unmount } = renderHook(
      () => useLectureNotesQuery({ lectureId, params: listParams }),
      { wrapper: createWrapper(queryClient) },
    );

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    expect(capturedSignal).toBeInstanceOf(AbortSignal);

    await act(async () => {
      await queryClient.cancelQueries({
        queryKey: noteKeys.list(lectureId, listParams),
      });
    });

    expect(capturedSignal?.aborted).toBe(true);
    unmount();
  });

  it('loads and caches paginated note lists', async () => {
    const list: LectureNoteListData = {
      items: [note],
      pagination: { limit: 5, offset: 0, total: 1 },
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: list }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const queryClient = createQueryClient();

    const { result } = renderHook(
      () => useLectureNotesQuery({ lectureId, params: listParams }),
      { wrapper: createWrapper(queryClient) },
    );

    await waitFor(() => {
      expect(result.current.data).toEqual(list);
    });
    expect(
      queryClient.getQueryData(noteKeys.list(lectureId, listParams)),
    ).toEqual(list);
  });
});

describe('useGenerateLectureNotesMutation', () => {
  it('does not retry and syncs the queued processing state after 202', async () => {
    setAccessToken('test-access-token');
    const queryClient = createQueryClient();
    queryClient.setQueryData(lectureKeys.processing(lectureId), {
      lecture_id: lectureId,
      processing_status: 'ready',
      processing_stage: 'notes_complete',
      processing_attempt: 1,
      processing_updated_at: '2026-12-28T12:00:00Z',
      error: null,
    });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const accepted = {
      lecture_id: lectureId,
      status: 'queued',
      status_url: `/api/v1/lectures/${lectureId}/processing`,
    };
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: accepted }, 202),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(
      () => useGenerateLectureNotesMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    await act(async () => {
      await result.current.mutateAsync({
        lectureId,
        subjectId,
        include_definitions: false,
      });
    });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(
      `http://127.0.0.1:8000/api/v1/lectures/${lectureId}/notes/generate`,
    );
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({
      include_definitions: false,
    });
    expect(queryClient.getQueryData(lectureKeys.processing(lectureId))).toMatchObject({
      lecture_id: lectureId,
      processing_status: 'queued',
      processing_stage: 'queued',
      processing_attempt: 0,
      error: null,
    });
    expect(queryClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'queued',
    });
    expect(
      queryClient.getQueryData<LectureListData>(
        lectureKeys.list(subjectId, { limit: 9, offset: 0 }),
      )?.items[0]?.processing_status,
    ).toBe('queued');
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.processing(lectureId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lectureId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
  });

  it('keeps previous notes intact, refreshes status on 409, and does not retry automatically', async () => {
    setAccessToken('test-access-token');
    const queryClient = createQueryClient();
    queryClient.setQueryData(noteKeys.list(lectureId, listParams), {
      items: [note],
      pagination: { limit: 5, offset: 0, total: 1 },
    });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: 'processing_in_progress',
            message: 'Lecture processing is already in progress.',
            details: null,
            request_id: 'req_notes_conflict',
          },
        },
        409,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(
      () => useGenerateLectureNotesMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    await act(async () => {
      await result.current
        .mutateAsync({ lectureId, subjectId })
        .catch(() => undefined);
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(
      queryClient.getQueryData<LectureNoteListData>(
        noteKeys.list(lectureId, listParams),
      )?.items,
    ).toEqual([note]);
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.processing(lectureId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lectureId),
    });
  });

  it('does not retry a network failure automatically', async () => {
    setAccessToken('test-access-token');
    const queryClient = createQueryClient();
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(
      () => useGenerateLectureNotesMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    await act(async () => {
      await result.current
        .mutateAsync({ lectureId, subjectId })
        .catch(() => undefined);
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    await waitFor(() => {
      expect(result.current.isError).toBe(true);
    });
  });
});
