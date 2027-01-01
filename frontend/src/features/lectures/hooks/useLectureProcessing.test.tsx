import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { lectureKeys } from './useLectures';
import {
  useLectureProcessingQuery,
  useRetryLectureProcessingMutation,
} from './useLectureProcessing';
import type {
  Lecture,
  LectureListData,
  LectureProcessing,
  LectureProcessingStatus,
} from '../types';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';
const listParams = { limit: 9, offset: 0 };

const lecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: null,
  recorded_at: null,
  processing_status: 'queued',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
};

function processing(
  status: LectureProcessingStatus,
  overrides: Partial<LectureProcessing> = {},
): LectureProcessing {
  return {
    lecture_id: lectureId,
    processing_status: status,
    processing_stage: status === 'ready' ? 'notes_complete' : status,
    processing_attempt: status === 'awaiting_upload' ? 0 : 1,
    processing_updated_at: '2026-12-28T12:00:00Z',
    error:
      status === 'failed'
        ? { code: 'processing_failed', message: 'Lecture processing failed.' }
        : null,
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function createTestQueryClient() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  queryClient.setQueryData(lectureKeys.detail(lectureId), lecture);
  queryClient.setQueryData<LectureListData>(
    lectureKeys.list(subjectId, listParams),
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
      <QueryClientProvider client={queryClient}>
        {children}
      </QueryClientProvider>
    );
  };
}

function mockProcessingResponses(...responses: Array<LectureProcessing | Error>) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = init?.method ?? 'GET';

    if (
      method === 'GET' &&
      url.pathname.endsWith(`/lectures/${lectureId}/processing`)
    ) {
      const next = responses.shift();
      if (!next) {
        return Promise.reject(new Error('Unexpected extra processing request'));
      }
      if (next instanceof Error) {
        return Promise.reject(next);
      }
      return Promise.resolve(jsonResponse({ data: next }));
    }

    return Promise.reject(new Error(`Unexpected ${method} ${url}`));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

async function advance(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function setVisibility(state: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    value: state,
  });
  document.dispatchEvent(new Event('visibilitychange'));
}

function renderProcessingHook(queryClient: QueryClient) {
  return renderHook(
    () =>
      useLectureProcessingQuery({
        lectureId,
        subjectId,
        hasUploadedAudio: true,
      }),
    { wrapper: createWrapper(queryClient) },
  );
}

afterEach(() => {
  vi.useRealTimers();
  setVisibility('visible');
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('useLectureProcessingQuery', () => {
  it('fetches on open, updates caches, polls through active states and stops on ready', async () => {
    vi.useFakeTimers();
    setAccessToken('test-access-token');
    const fetchMock = mockProcessingResponses(
      processing('queued'),
      processing('transcribing'),
      processing('ready'),
      processing('ready'),
    );
    const queryClient = createTestQueryClient();

    const { result } = renderProcessingHook(queryClient);
    await advance(1);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain(`/api/v1/lectures/${lectureId}/processing`);
    expect(new Headers(init.headers).get('Authorization')).toBe(
      'Bearer test-access-token',
    );
    expect(result.current.data?.processing_status).toBe('queued');
    expect(queryClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'queued',
    });
    expect(
      queryClient.getQueryData<LectureListData>(
        lectureKeys.list(subjectId, listParams),
      )?.items[0]?.processing_status,
    ).toBe('queued');

    await advance(2_500);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.data?.processing_status).toBe('transcribing');
    expect(queryClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'transcribing',
    });

    await advance(2_500);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(result.current.data?.processing_status).toBe('ready');
    expect(queryClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'ready',
    });

    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('keeps polling a long active job at bounded intervals', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      if (
        (init?.method ?? 'GET') === 'GET' &&
        url.pathname.endsWith(`/lectures/${lectureId}/processing`)
      ) {
        return Promise.resolve(jsonResponse({ data: processing('queued') }));
      }
      return Promise.reject(new Error('Unexpected request'));
    });
    vi.stubGlobal('fetch', fetchMock);
    const queryClient = createTestQueryClient();
    renderProcessingHook(queryClient);

    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await advance(2_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await advance(500);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await advance(60_000);
    const callsAfterMinute = fetchMock.mock.calls.length;
    expect(callsAfterMinute).toBeGreaterThanOrEqual(6);
    expect(callsAfterMinute).toBeLessThanOrEqual(12);

    await advance(60_000);
    const callsAfterTwoMinutes = fetchMock.mock.calls.length;
    expect(callsAfterTwoMinutes - callsAfterMinute).toBeLessThanOrEqual(6);
  });

  it('stops polling after a failed processing state', async () => {
    vi.useFakeTimers();
    const fetchMock = mockProcessingResponses(processing('failed'));
    const queryClient = createTestQueryClient();
    const { result } = renderProcessingHook(queryClient);

    await advance(1);
    expect(result.current.data?.processing_status).toBe('failed');
    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does not poll an awaiting-upload lecture continuously', async () => {
    vi.useFakeTimers();
    const fetchMock = mockProcessingResponses(processing('awaiting_upload'));
    const queryClient = createTestQueryClient();
    renderProcessingHook(queryClient);

    await advance(1);
    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('pauses while the tab is hidden and resumes when it becomes visible', async () => {
    vi.useFakeTimers();
    setVisibility('hidden');
    const fetchMock = mockProcessingResponses(
      processing('queued'),
      processing('transcribing'),
      processing('transcribing'),
      processing('ready'),
    );
    const queryClient = createTestQueryClient();
    const { result } = renderProcessingHook(queryClient);

    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.data?.processing_status).toBe('queued');

    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    setVisibility('visible');
    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.data?.processing_status).toBe('transcribing');

    await advance(2_500);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('keeps the last active state during an API outage and retries after a bounded delay', async () => {
    vi.useFakeTimers();
    const fetchMock = mockProcessingResponses(
      processing('queued'),
      new TypeError('Failed to fetch'),
      processing('ready'),
    );
    const queryClient = createTestQueryClient();
    const { result } = renderProcessingHook(queryClient);

    await advance(1);
    expect(result.current.data?.processing_status).toBe('queued');

    await advance(2_500);
    await advance(10);
    await advance(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const processingState = queryClient.getQueryState<LectureProcessing>(
      lectureKeys.processing(lectureId),
    );
    expect(processingState?.status).toBe('error');
    expect(String(processingState?.error)).toMatch(/Could not connect/);
    expect(processingState?.data?.processing_status).toBe('queued');
    expect(result.current.data?.processing_status).toBe('queued');
    expect(queryClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'queued',
    });

    await advance(10_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    await advance(2_000);
    await advance(10);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(result.current.data?.processing_status).toBe('ready');
  });

  it('stops polling after the workspace unmounts', async () => {
    vi.useFakeTimers();
    const fetchMock = mockProcessingResponses(
      processing('queued'),
      processing('queued'),
      processing('queued'),
    );
    const queryClient = createTestQueryClient();
    const { unmount } = renderProcessingHook(queryClient);

    await advance(1);
    await advance(2_500);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    unmount();
    await advance(60_000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe('useRetryLectureProcessingMutation', () => {
  it('posts the retry, stores the queued status and refreshes lecture queries', async () => {
    setAccessToken('test-access-token');
    const queueClient = createTestQueryClient();
    queryClientSetFailedState(queueClient);
    const invalidateSpy = vi.spyOn(queueClient, 'invalidateQueries');
    const retried = processing('queued', {
      processing_attempt: 0,
      processing_updated_at: '2026-12-28T12:10:00Z',
    });
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ data: retried }, 202));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(
      () => useRetryLectureProcessingMutation(),
      { wrapper: createWrapper(queueClient) },
    );

    await act(async () => {
      await result.current.mutateAsync({ lectureId, subjectId });
    });

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toContain(`/api/v1/lectures/${lectureId}/processing/retry`);
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({});
    expect(queueClient.getQueryData(lectureKeys.processing(lectureId))).toEqual(
      retried,
    );
    expect(queueClient.getQueryData(lectureKeys.detail(lectureId))).toMatchObject({
      processing_status: 'queued',
    });
    expect(
      queueClient.getQueryData<LectureListData>(
        lectureKeys.list(subjectId, listParams),
      )?.items[0]?.processing_status,
    ).toBe('queued');
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lectureId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
  });

  it('refreshes processing state after a 409 conflict and does not retry automatically', async () => {
    setAccessToken('test-access-token');
    const queryClient = createTestQueryClient();
    queryClientSetFailedState(queryClient);
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: 'processing_not_retryable',
            message: 'This lecture cannot be retried yet.',
            details: null,
            request_id: 'req_retry',
          },
        },
        409,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(
      () => useRetryLectureProcessingMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    let caught: unknown;
    await act(async () => {
      await result.current
        .mutateAsync({ lectureId, subjectId })
        .catch((error: unknown) => {
          caught = error;
        });
    });

    expect(caught).toMatchObject({
      status: 409,
      code: 'processing_not_retryable',
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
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
});

function queryClientSetFailedState(queryClient: QueryClient) {
  const failedDetail: Lecture = {
    ...lecture,
    processing_status: 'failed',
  };
  queryClient.setQueryData(lectureKeys.detail(lectureId), failedDetail);
  queryClient.setQueryData(
    lectureKeys.processing(lectureId),
    processing('failed'),
  );
  queryClient.setQueryData<LectureListData>(
    lectureKeys.list(subjectId, listParams),
    {
      items: [failedDetail],
      pagination: { limit: 9, offset: 0, total: 1 },
    },
  );
}
