import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { FakeXMLHttpRequest } from '@/test/fakeXhr';
import { useUploadLectureAudioMutation } from './useAudioUpload';
import { lectureKeys } from './useLectures';
import type { Lecture, LectureAudioUploadResult } from '../types';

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

const uploadResult: LectureAudioUploadResult = {
  lecture_id: lecture.id,
  audio: {
    display_name: 'lecture.mp3',
    content_type: 'audio/mpeg',
    size_bytes: 1024,
    duration_seconds: 90,
    uploaded_at: '2026-12-28T11:30:00Z',
  },
  processing_status: 'queued',
  processing_stage: 'queued',
  processing_attempt: 1,
  status_url: `/api/v1/lectures/${lecture.id}/processing-status`,
};

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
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

function variables() {
  return {
    lectureId: lecture.id,
    subjectId,
    file: new File(['audio'], 'lecture.mp3', { type: 'audio/mpeg' }),
    language: 'en' as const,
  };
}

async function waitForXhr(): Promise<FakeXMLHttpRequest> {
  await waitFor(() => {
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });
  return FakeXMLHttpRequest.instances[0]!;
}

afterEach(() => {
  FakeXMLHttpRequest.reset();
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('useUploadLectureAudioMutation', () => {
  it('updates the lecture cache and invalidates lecture detail and lists after 202', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(lectureKeys.detail(lecture.id), lecture);
    queryClient.setQueryData(lectureKeys.transcript(lecture.id), {
      id: 'old-transcript',
      lecture_id: lecture.id,
      language: 'en',
      text: 'Old recording transcript.',
      segments: [],
      created_at: '2026-12-20T10:00:00Z',
    });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(
      () => useUploadLectureAudioMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    let uploadPromise!: Promise<LectureAudioUploadResult>;
    act(() => {
      uploadPromise = result.current.mutateAsync(variables());
    });
    const xhr = await waitForXhr();

    await act(async () => {
      xhr.respond(202, { data: uploadResult });
      await uploadPromise;
    });

    expect(queryClient.getQueryData(lectureKeys.detail(lecture.id))).toEqual({
      ...lecture,
      processing_status: 'queued',
      updated_at: uploadResult.audio.uploaded_at,
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lecture.id),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.processing(lecture.id),
    });
    expect(queryClient.getQueryData(lectureKeys.processing(lecture.id))).toEqual({
      lecture_id: lecture.id,
      processing_status: 'queued',
      processing_stage: 'queued',
      processing_attempt: 1,
      processing_updated_at: uploadResult.audio.uploaded_at,
      error: null,
    });
    expect(
      queryClient.getQueryData(lectureKeys.transcript(lecture.id)),
    ).toBeUndefined();
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    expect(xhr.headers.authorization).toBe('Bearer test-access-token');
  });

  it('does not retry a 409 conflict and refreshes the lecture and lists', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(lectureKeys.detail(lecture.id), {
      ...lecture,
      processing_status: 'ready',
    });
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(
      () => useUploadLectureAudioMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    let caught: unknown;
    let promise!: Promise<void>;
    act(() => {
      promise = result.current
        .mutateAsync(variables())
        .then(() => undefined)
        .catch((error: unknown) => {
          caught = error;
        });
    });
    const xhr = await waitForXhr();

    await act(async () => {
      xhr.respond(409, {
        error: {
          code: 'processing_in_progress',
          message:
            'Lecture audio cannot be replaced during active processing.',
          details: null,
          request_id: 'req_conflict',
        },
      });
      await promise;
    });

    expect(caught).toMatchObject({
      status: 409,
      code: 'processing_in_progress',
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lecture.id),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
  });

  it('refreshes the lecture after a network interruption without retrying', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(lectureKeys.detail(lecture.id), lecture);
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    const { result } = renderHook(
      () => useUploadLectureAudioMutation(),
      { wrapper: createWrapper(queryClient) },
    );

    let caught: unknown;
    let promise!: Promise<void>;
    act(() => {
      promise = result.current
        .mutateAsync(variables())
        .then(() => undefined)
        .catch((error: unknown) => {
          caught = error;
        });
    });
    const xhr = await waitForXhr();

    await act(async () => {
      xhr.emitError();
      await promise;
    });

    expect(caught).toMatchObject({ status: 0, code: 'network_error' });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(lecture.id),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
  });
});
