import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  apiClient,
  configureAuthHandlers,
  setAccessToken,
} from './apiClient';
import { FakeXMLHttpRequest } from '@/test/fakeXhr';

function formData(): FormData {
  const data = new FormData();
  data.append('file', new File(['audio'], 'lecture.mp3', { type: 'audio/mpeg' }));
  return data;
}

afterEach(() => {
  FakeXMLHttpRequest.reset();
  setAccessToken(null);
  configureAuthHandlers({ refresh: null, onUnauthorized: null });
  vi.unstubAllGlobals();
});

describe('apiClient.upload', () => {
  it('uses XHR, the central base URL, bearer token and browser multipart boundary', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');

    const promise = apiClient.upload('/lectures/abc/audio', formData());
    const xhr = FakeXMLHttpRequest.instances[0]!;

    expect(xhr.method).toBe('POST');
    expect(xhr.url).toBe(`${API_BASE_URL}/lectures/abc/audio`);
    expect(xhr.headers.authorization).toBe('Bearer upload-token');
    expect(xhr.headers.accept).toBe('application/json');
    expect(xhr.headers['content-type']).toBeUndefined();

    xhr.respond(202, { data: { accepted: true } });

    await expect(promise).resolves.toEqual({ data: { accepted: true } });
  });

  it('reports upload progress and handles unknown totals', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const onProgress = vi.fn();

    const promise = apiClient.upload('/lectures/abc/audio', formData(), {
      onProgress,
    });
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.emitProgress(50, 200);
    xhr.emitProgress(60, 0, false);

    expect(onProgress).toHaveBeenNthCalledWith(1, {
      loaded: 50,
      total: 200,
      percent: 25,
    });
    expect(onProgress).toHaveBeenNthCalledWith(2, {
      loaded: 60,
      total: 0,
      percent: null,
    });

    xhr.respond(202, { data: {} });
    await promise;
  });

  it('preserves the backend error envelope, status and request id', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);

    const promise = apiClient.upload('/lectures/abc/audio', formData());
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.respond(
      413,
      {
        error: {
          code: 'audio_duration_limit_exceeded',
          message: 'The audio file exceeds the configured duration limit.',
          details: null,
          request_id: 'req_duration',
        },
      },
      { statusText: 'Payload Too Large' },
    );

    await expect(promise).rejects.toMatchObject({
      status: 413,
      code: 'audio_duration_limit_exceeded',
      message: 'The audio file exceeds the configured duration limit.',
      requestId: 'req_duration',
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('rejects network failures and does not retry automatically', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);

    const promise = apiClient.upload('/lectures/abc/audio', formData());
    const xhr = FakeXMLHttpRequest.instances[0]!;

    xhr.emitError();

    await expect(promise).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('aborts the XHR when the provided signal is aborted', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const controller = new AbortController();

    const promise = apiClient.upload('/lectures/abc/audio', formData(), {
      signal: controller.signal,
    });
    const xhr = FakeXMLHttpRequest.instances[0]!;

    controller.abort();

    await expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    expect(xhr.aborted).toBe(true);
  });

  it('does not create an XHR when the signal is already aborted', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    const controller = new AbortController();
    controller.abort();

    await expect(
      apiClient.upload('/lectures/abc/audio', formData(), {
        signal: controller.signal,
      }),
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(FakeXMLHttpRequest.instances).toHaveLength(0);
  });
});
