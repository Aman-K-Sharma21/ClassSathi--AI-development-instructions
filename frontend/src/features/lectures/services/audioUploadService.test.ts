import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  configureAuthHandlers,
  setAccessToken,
} from '@/services/apiClient';
import { FakeXMLHttpRequest } from '@/test/fakeXhr';
import type { LectureAudioUploadResult } from '../types';
import { uploadLectureAudio } from './audioUploadService';

const lectureId = '44444444-4444-4444-8444-444444444444';

const uploadResult: LectureAudioUploadResult = {
  lecture_id: lectureId,
  audio: {
    display_name: 'lecture.mp3',
    content_type: 'audio/mpeg',
    size_bytes: 1024,
    duration_seconds: 125,
    uploaded_at: '2026-12-28T10:00:00Z',
  },
  processing_status: 'queued',
  processing_stage: 'queued',
  processing_attempt: 1,
  status_url: `/api/v1/lectures/${lectureId}/processing-status`,
};

function audioFile(name = 'lecture.mp3', type = 'audio/mpeg'): File {
  return new File(['audio-bytes'], name, { type });
}

function jsonError(code: string, message: string, requestId = 'req_test') {
  return {
    error: { code, message, details: null, request_id: requestId },
  };
}

afterEach(() => {
  FakeXMLHttpRequest.reset();
  setAccessToken(null);
  configureAuthHandlers({ refresh: null, onUnauthorized: null });
  vi.unstubAllGlobals();
});

describe('uploadLectureAudio', () => {
  it('posts multipart FormData to the lecture audio endpoint with bearer auth', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const onProgress = vi.fn();

    const promise = uploadLectureAudio(
      lectureId,
      { file: audioFile(), language: null },
      { onProgress },
    );
    const xhr = FakeXMLHttpRequest.instances[0]!;

    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    expect(xhr.method).toBe('POST');
    expect(xhr.url).toBe(`${API_BASE_URL}/lectures/${lectureId}/audio`);
    expect(xhr.headers.authorization).toBe('Bearer test-access-token');
    expect(xhr.headers.accept).toBe('application/json');
    expect(xhr.headers['content-type']).toBeUndefined();
    expect(xhr.body).toBeInstanceOf(FormData);
    expect(xhr.body?.get('file')).toBeInstanceOf(File);
    expect(xhr.body?.has('language')).toBe(false);

    xhr.emitProgress(256, 1024);
    expect(onProgress).toHaveBeenCalledWith({
      loaded: 256,
      total: 1024,
      percent: 25,
    });

    xhr.respond(202, { data: uploadResult });

    await expect(promise).resolves.toEqual(uploadResult);
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('sends the exact Assamese language code when selected', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');

    const promise = uploadLectureAudio(lectureId, {
      file: audioFile('recording.webm', 'audio/webm'),
      language: 'as',
    });
    const xhr = FakeXMLHttpRequest.instances[0]!;

    expect(xhr.body?.get('language')).toBe('as');

    xhr.respond(202, { data: uploadResult });
    await promise;
  });

  it('reports unknown totals as an indeterminate progress value', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const onProgress = vi.fn();

    const promise = uploadLectureAudio(
      lectureId,
      { file: audioFile(), language: 'en' },
      { onProgress },
    );
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.emitProgress(500, 0, false);
    expect(onProgress).toHaveBeenCalledWith({
      loaded: 500,
      total: 0,
      percent: null,
    });

    xhr.respond(202, { data: uploadResult });
    await promise;
  });

  it('preserves backend error envelopes for validation and conflict responses', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');

    const promise = uploadLectureAudio(lectureId, {
      file: audioFile(),
      language: null,
    });
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.respond(
      409,
      jsonError(
        'processing_in_progress',
        'Lecture audio cannot be replaced during active processing.',
        'req_conflict',
      ),
    );

    await expect(promise).rejects.toMatchObject({
      status: 409,
      code: 'processing_in_progress',
      message:
        'Lecture audio cannot be replaced during active processing.',
      requestId: 'req_conflict',
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('maps an interrupted connection to a network error without retrying', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');

    const promise = uploadLectureAudio(lectureId, {
      file: audioFile(),
      language: null,
    });
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.emitError();

    await expect(promise).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('rejects with AbortError when the upload signal is aborted', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('test-access-token');
    const controller = new AbortController();

    const promise = uploadLectureAudio(
      lectureId,
      { file: audioFile(), language: null },
      { signal: controller.signal },
    );
    const xhr = FakeXMLHttpRequest.instances[0]!;

    controller.abort();

    await expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    expect(xhr.aborted).toBe(true);
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('retries once after a 401 refresh using the new in-memory token', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('expired-token');
    const refresh = vi.fn().mockResolvedValue({
      status: 'refreshed',
      accessToken: 'fresh-token',
    });
    configureAuthHandlers({ refresh });

    const promise = uploadLectureAudio(lectureId, {
      file: audioFile(),
      language: null,
    });
    const first = FakeXMLHttpRequest.instances[0]!;
    first.respond(
      401,
      jsonError('invalid_token', 'The access token is invalid.'),
    );

    await vi.waitFor(() => {
      expect(FakeXMLHttpRequest.instances).toHaveLength(2);
    });
    const second = FakeXMLHttpRequest.instances[1]!;
    expect(second.headers.authorization).toBe('Bearer fresh-token');
    second.respond(202, { data: uploadResult });

    await expect(promise).resolves.toEqual(uploadResult);
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});
