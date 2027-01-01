import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { FakeXMLHttpRequest } from '@/test/fakeXhr';
import { lectureKeys } from '../hooks/useLectures';
import type { Lecture, LectureAudioUploadResult } from '../types';
import { LectureAudioUpload } from './LectureAudioUpload';

const subjectId = '11111111-1111-4111-8111-111111111111';
const baseLecture: Lecture = {
  id: '44444444-4444-4444-8444-444444444444',
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: null,
  processing_status: 'awaiting_upload',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
};

const uploadResult: LectureAudioUploadResult = {
  lecture_id: baseLecture.id,
  audio: {
    display_name: 'cell-structure.mp3',
    content_type: 'audio/mpeg',
    size_bytes: 1_536_000,
    duration_seconds: 125,
    uploaded_at: '2026-12-28T12:00:00Z',
  },
  processing_status: 'queued',
  processing_stage: 'queued',
  processing_attempt: 1,
  status_url: `/api/v1/lectures/${baseLecture.id}/processing-status`,
};

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
}

function renderUpload(lecture: Lecture = baseLecture) {
  const queryClient = createTestQueryClient();
  const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');
  const view = render(
    <QueryClientProvider client={queryClient}>
      <LectureAudioUpload lecture={lecture} />
    </QueryClientProvider>,
  );

  return { queryClient, invalidateSpy, ...view };
}

function audioFile(
  name: string,
  type: string,
  content: BlobPart = 'audio-bytes',
): File {
  return new File([content], name, { type });
}

function selectFile(file: File) {
  const input = screen.getByLabelText('Choose an audio file');
  fireEvent.change(input, { target: { files: [file] } });
}

async function waitForXhr(): Promise<FakeXMLHttpRequest> {
  await waitFor(() => {
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });
  return FakeXMLHttpRequest.instances[0]!;
}

function errorPayload(code: string, message: string, requestId = 'req_test') {
  return {
    error: { code, message, details: null, request_id: requestId },
  };
}

afterEach(() => {
  FakeXMLHttpRequest.reset();
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LectureAudioUpload', () => {
  it('uploads with progress, prevents duplicate submission and shows only the accepted queued state', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(lectureKeys.detail(baseLecture.id), baseLecture);
    const invalidateSpy = vi.spyOn(queryClient, 'invalidateQueries');

    render(
      <QueryClientProvider client={queryClient}>
        <LectureAudioUpload lecture={baseLecture} />
      </QueryClientProvider>,
    );

    const file = audioFile(
      'cell-structure.mp3',
      'audio/mpeg',
      new Uint8Array(1024),
    );
    selectFile(file);
    fireEvent.change(screen.getByLabelText('Spoken language'), {
      target: { value: 'hi' },
    });

    expect(screen.getByText('cell-structure.mp3')).toBeTruthy();
    expect(screen.getByText('MP3')).toBeTruthy();
    expect(screen.getByText(/Selected language: Hindi/)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Upload recording' }));
    const xhr = await waitForXhr();

    expect(xhr.url).toMatch(
      new RegExp(`/api/v1/lectures/${baseLecture.id}/audio$`),
    );
    expect(xhr.headers.authorization).toBe('Bearer upload-token');
    expect(xhr.headers['content-type']).toBeUndefined();
    expect(xhr.body?.get('file')).toBe(file);
    expect(xhr.body?.get('language')).toBe('hi');

    const uploadingButton = screen.getByRole('button', {
      name: /Uploading/,
    }) as HTMLButtonElement;
    expect(uploadingButton.disabled).toBe(true);

    fireEvent.submit(uploadingButton.closest('form')!);
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);

    act(() => {
      xhr.emitProgress(256, 1024);
    });
    expect(screen.getByText('Uploading 25%')).toBeTruthy();
    expect(
      screen.getByRole('progressbar', { name: 'Upload progress' })
        .getAttribute('aria-valuenow'),
    ).toBe('25');

    await act(async () => {
      xhr.respond(202, { data: uploadResult });
    });

    expect(
      await screen.findByRole('heading', { name: 'Recording accepted' }),
    ).toBeTruthy();
    expect(screen.getByText('cell-structure.mp3')).toBeTruthy();
    expect(screen.getAllByText('Queued').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('1.5 MB')).toBeTruthy();
    expect(screen.getByText('2:05')).toBeTruthy();
    expect(
      screen.getByText(/Transcription and notes are not ready yet/),
    ).toBeTruthy();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Upload recording' }),
    ).toBeNull();

    expect(queryClient.getQueryData(lectureKeys.detail(baseLecture.id))).toEqual({
      ...baseLecture,
      processing_status: 'queued',
      updated_at: uploadResult.audio.uploaded_at,
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(baseLecture.id),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('requires confirmation before replacing existing audio and explains the consequences', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    renderUpload({ ...baseLecture, processing_status: 'ready' });

    expect(
      screen.getByText(/This lecture already has a stored recording/),
    ).toBeTruthy();

    const replacementFile = audioFile('new-recording.wav', 'audio/wav');
    selectFile(replacementFile);
    fireEvent.click(screen.getByRole('button', { name: 'Replace recording' }));

    expect(
      screen.getByRole('heading', {
        name: /Replace the recording for “Cell structure”/,
      }),
    ).toBeTruthy();
    expect(
      screen.getByText(
        /old audio file is removed after the new upload is saved/,
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(/Earlier transcript and note versions remain stored/),
    ).toBeTruthy();
    expect(FakeXMLHttpRequest.instances).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(
        screen.queryByRole('heading', {
          name: /Replace the recording for/,
        }),
      ).toBeNull();
    });
    expect(FakeXMLHttpRequest.instances).toHaveLength(0);

    fireEvent.click(screen.getByRole('button', { name: 'Replace recording' }));
    fireEvent.click(
      screen.getByRole('button', { name: 'Upload and replace' }),
    );
    const xhr = await waitForXhr();

    expect(xhr.body?.get('file')).toBe(replacementFile);
    expect(xhr.body?.has('language')).toBe(false);

    await act(async () => {
      xhr.respond(202, { data: uploadResult });
    });

    expect(
      await screen.findByRole('heading', { name: 'Recording accepted' }),
    ).toBeTruthy();
  });

  it('shows a clear conflict message and refreshes when the server rejects a replacement with 409', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    const { invalidateSpy } = renderUpload({
      ...baseLecture,
      processing_status: 'ready',
    });

    selectFile(audioFile('new-recording.m4a', 'audio/mp4'));
    fireEvent.click(screen.getByRole('button', { name: 'Replace recording' }));
    fireEvent.click(
      screen.getByRole('button', { name: 'Upload and replace' }),
    );
    const xhr = await waitForXhr();

    await act(async () => {
      xhr.respond(
        409,
        errorPayload(
          'processing_in_progress',
          'Lecture audio cannot be replaced during active processing.',
          'req_conflict',
        ),
      );
    });

    expect(
      await screen.findByText(/This lecture is already being processed/),
    ).toBeTruthy();
    expect(screen.getByText(/Request ID: req_conflict/)).toBeTruthy();
    expect(screen.queryByText('Recording accepted')).toBeNull();
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.detail(baseLecture.id),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: lectureKeys.subjectLists(subjectId),
    });
  });

  it('handles an interrupted connection honestly and allows a manual retry', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    renderUpload();

    const file = audioFile('lecture.mp3', 'audio/mpeg');
    selectFile(file);
    fireEvent.click(screen.getByRole('button', { name: 'Upload recording' }));
    const xhr = await waitForXhr();

    act(() => {
      xhr.emitError();
    });

    expect(
      await screen.findByText(/upload connection was interrupted/),
    ).toBeTruthy();
    expect(screen.queryByText('Recording accepted')).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByText('lecture.mp3')).toBeTruthy();
    expect(
      (
        screen.getByRole('button', {
          name: 'Upload recording',
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });

  it('cancels an in-progress upload without showing a success state', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    renderUpload();

    selectFile(audioFile('lecture.webm', 'audio/webm'));
    fireEvent.click(screen.getByRole('button', { name: 'Upload recording' }));
    const xhr = await waitForXhr();

    act(() => {
      xhr.emitProgress(100, 400);
    });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel upload' }));

    expect(
      await screen.findByText(
        /Upload cancelled before the server confirmed the recording/,
      ),
    ).toBeTruthy();
    expect(xhr.aborted).toBe(true);
    expect(screen.queryByText('Recording accepted')).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(xhr.body?.has('language')).toBe(false);
  });

  it('blocks invalid files before any upload request starts', () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    setAccessToken('upload-token');
    renderUpload();

    selectFile(audioFile('notes.txt', 'text/plain'));
    expect(screen.getByText(/Unsupported file type/)).toBeTruthy();
    expect(
      (
        screen.getByRole('button', {
          name: 'Upload recording',
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true);

    selectFile(audioFile('empty.mp3', 'audio/mpeg', new Uint8Array(0)));
    expect(screen.getByText(/This file is empty/)).toBeTruthy();

    selectFile(audioFile('mismatch.mp3', 'text/plain'));
    expect(
      screen.getByText(/does not match the \.mp3 extension/),
    ).toBeTruthy();

    expect(FakeXMLHttpRequest.instances).toHaveLength(0);
    expect(screen.queryByText('Recording accepted')).toBeNull();
  });

  it('hides the upload controls while backend processing is active', () => {
    renderUpload({ ...baseLecture, processing_status: 'transcribing' });

    expect(
      screen.getByText(
        /Upload is unavailable while this lecture is being processed/,
      ),
    ).toBeTruthy();
    expect(
      screen.queryByRole('button', { name: 'Browse files' }),
    ).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Upload recording' }),
    ).toBeNull();
  });
});
