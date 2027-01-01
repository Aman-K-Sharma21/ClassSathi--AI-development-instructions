import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { lectureKeys } from './useLectures';
import { useLectureTranscriptQuery } from './useLectureTranscript';
import type { LectureTranscript } from '../types';

const lectureId = '44444444-4444-4444-8444-444444444444';

const transcript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: lectureId,
  language: 'hi',
  text: 'कोशिका जीवन की मूल इकाई है।',
  segments: [
    {
      start_seconds: 0,
      end_seconds: 4,
      text: 'कोशिका जीवन की मूल इकाई है।',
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

describe('useLectureTranscriptQuery', () => {
  it('does not request the transcript while disabled', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const queryClient = createTestQueryClient();

    const { result } = renderHook(
      () =>
        useLectureTranscriptQuery({
          lectureId,
          enabled: false,
        }),
      { wrapper: createWrapper(queryClient) },
    );

    expect(result.current.fetchStatus).toBe('idle');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('caches fresh transcript data and refreshes after invalidation', async () => {
    setAccessToken('test-access-token');
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: transcript }));
    vi.stubGlobal('fetch', fetchMock);
    const queryClient = createTestQueryClient();

    const first = renderHook(
      () => useLectureTranscriptQuery({ lectureId, enabled: true }),
      { wrapper: createWrapper(queryClient) },
    );

    await waitFor(() => {
      expect(first.result.current.data).toEqual(transcript);
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    first.unmount();

    const second = renderHook(
      () => useLectureTranscriptQuery({ lectureId, enabled: true }),
      { wrapper: createWrapper(queryClient) },
    );

    expect(second.result.current.data).toEqual(transcript);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: lectureKeys.transcript(lectureId),
      });
    });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });
    expect(second.result.current.data).toEqual(transcript);
  });

  it('passes an AbortSignal and aborts the request when the query is cancelled', async () => {
    setAccessToken('test-access-token');
    const fetchMock = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('The request was aborted.', 'AbortError'));
          });
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const queryClient = createTestQueryClient();

    renderHook(
      () => useLectureTranscriptQuery({ lectureId, enabled: true }),
      { wrapper: createWrapper(queryClient) },
    );

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const signal = init.signal as AbortSignal;

    expect(signal).toBeInstanceOf(AbortSignal);
    expect(signal.aborted).toBe(false);

    await act(async () => {
      await queryClient.cancelQueries({
        queryKey: lectureKeys.transcript(lectureId),
      });
    });

    await waitFor(() => {
      expect(signal.aborted).toBe(true);
    });
  });
});
