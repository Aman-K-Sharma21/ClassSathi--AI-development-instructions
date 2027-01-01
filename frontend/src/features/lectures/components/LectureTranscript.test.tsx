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
  within,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { lectureKeys } from '../hooks/useLectures';
import type {
  Lecture,
  LectureProcessing,
  LectureProcessingStatus,
  LectureTranscript,
} from '../types';
import {
  LectureTranscript as LectureTranscriptComponent,
  type TranscriptFocusRequest,
} from './LectureTranscript';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';

const baseLecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: null,
  processing_status: 'ready',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-28T12:00:00Z',
};

const defaultTranscript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: lectureId,
  language: 'en',
  text: 'Cells are the basic units of life.\nThey contain specialized structures.',
  segments: [
    {
      start_seconds: 0,
      end_seconds: 3.2,
      text: 'Cells are the basic units of life.',
    },
    {
      start_seconds: 3.2,
      end_seconds: 6.4,
      text: 'They contain specialized structures.',
    },
  ],
  created_at: '2026-12-28T12:00:00Z',
};

type MockReply = { status?: number; body: unknown } | Error;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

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

function processingReply(status: LectureProcessingStatus): MockReply {
  return { body: { data: processing(status) } };
}

function transcriptReply(
  transcript: Partial<LectureTranscript> = {},
): MockReply {
  return { body: { data: { ...defaultTranscript, ...transcript } } };
}

function transcriptError(
  status: number,
  code: string,
  message: string,
): MockReply {
  return {
    status,
    body: {
      error: {
        code,
        message,
        details: null,
        request_id: 'req_transcript',
      },
    },
  };
}

function toResponse(reply: MockReply): Promise<Response> {
  if (reply instanceof Error) {
    return Promise.reject(reply);
  }
  return Promise.resolve(jsonResponse(reply.body, reply.status ?? 200));
}

function renderTranscript({
  lectureStatus = 'ready',
  processingReplies = [processingReply(lectureStatus)],
  transcriptReplies = [transcriptReply()],
  focusSource = null,
}: {
  lectureStatus?: LectureProcessingStatus;
  processingReplies?: MockReply[];
  transcriptReplies?: MockReply[];
  focusSource?: TranscriptFocusRequest | null;
} = {}) {
  let processingIndex = 0;
  let transcriptIndex = 0;
  const fetchMock = vi.fn(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = init?.method ?? 'GET';

      if (
        method === 'GET' &&
        url.pathname.endsWith(`/lectures/${lectureId}/processing`)
      ) {
        const reply =
          processingReplies[
            Math.min(processingIndex, processingReplies.length - 1)
          ]!;
        processingIndex += 1;
        return toResponse(reply);
      }

      if (
        method === 'GET' &&
        url.pathname.endsWith(`/lectures/${lectureId}/transcript`)
      ) {
        const reply =
          transcriptReplies[
            Math.min(transcriptIndex, transcriptReplies.length - 1)
          ]!;
        transcriptIndex += 1;
        return toResponse(reply);
      }

      return Promise.reject(new Error(`Unexpected ${method} ${url}`));
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');

  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  const view = render(
    <QueryClientProvider client={queryClient}>
      <LectureTranscriptComponent
        lecture={{ ...baseLecture, processing_status: lectureStatus }}
        subjectName="Biology"
        focusSource={focusSource}
      />
    </QueryClientProvider>,
  );

  const callsTo = (suffix: string) =>
    fetchMock.mock.calls.filter(([input]) =>
      String(input).endsWith(suffix),
    ).length;

  return {
    fetchMock,
    queryClient,
    processingCalls: () => callsTo(`/lectures/${lectureId}/processing`),
    transcriptCalls: () => callsTo(`/lectures/${lectureId}/transcript`),
    ...view,
  };
}

function setClipboard(writeText: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });
}

afterEach(() => {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: undefined,
  });
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LectureTranscript', () => {
  it('renders the transcript context, language and timestamped segments', async () => {
    const { container, queryClient, processingCalls, transcriptCalls } =
      renderTranscript();

    expect(
      screen.getByRole('heading', { name: 'Transcript' }),
    ).toBeTruthy();
    expect(screen.getByText('Cell structure · Biology')).toBeTruthy();

    const firstSegmentText = await screen.findByText(
      'Cells are the basic units of life.',
    );
    expect(firstSegmentText).toBeTruthy();
    expect(screen.getByText('Language: English')).toBeTruthy();
    expect(screen.getByText(/Saved /)).toBeTruthy();
    expect(screen.getByText('Available')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Full transcript' })).toBeTruthy();
    expect(container.textContent).toContain(
      'Cells are the basic units of life.\nThey contain specialized structures.',
    );

    const segments = screen.getByRole('list', {
      name: 'Transcript segments',
    });
    const items = within(segments).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(within(items[0]!).getByText('00:00:00 – 00:00:03')).toBeTruthy();
    expect(within(items[1]!).getByText('00:00:03 – 00:00:06')).toBeTruthy();
    expect(
      within(items[1]!).getByText('They contain specialized structures.'),
    ).toBeTruthy();

    expect(processingCalls()).toBe(1);
    expect(transcriptCalls()).toBe(1);
    expect(queryClient.getQueryData(lectureKeys.transcript(lectureId))).toEqual(
      defaultTranscript,
    );
  });

  it('does not claim the transcript is available when its text is empty', async () => {
    renderTranscript({
      transcriptReplies: [
        transcriptReply({
          text: '   ',
          segments: [
            { start_seconds: 0, end_seconds: 1, text: 'Segments ignored' },
          ],
        }),
      ],
    });

    expect(await screen.findByText('Transcript is empty')).toBeTruthy();
    expect(
      screen.getByText(/server returned a transcript without readable text/),
    ).toBeTruthy();
    expect(
      screen.queryByRole('list', { name: 'Transcript segments' }),
    ).toBeNull();
    expect(screen.queryByLabelText('Search transcript')).toBeNull();
    expect(
      screen.queryByRole('button', { name: 'Copy transcript' }),
    ).toBeNull();
    expect(screen.queryByText('Available')).toBeNull();
  });

  it('shows the backend language, including Assamese, and a safe fallback', async () => {
    const first = renderTranscript({
      transcriptReplies: [transcriptReply({ language: 'as' })],
    });

    expect(await screen.findByText('Language: Assamese')).toBeTruthy();
    first.unmount();

    renderTranscript({
      transcriptReplies: [transcriptReply({ language: null })],
    });

    expect(
      await screen.findByText('Language: Language not reported'),
    ).toBeTruthy();
  });

  it('renders continuous transcript text when segments are absent or empty', async () => {
    const { container } = renderTranscript({
      transcriptReplies: [
        transcriptReply({
          segments: [],
          text: 'First line of the lecture.\nSecond line of the lecture.',
        }),
      ],
    });

    expect(
      await screen.findByText(/First line of the lecture/),
    ).toBeTruthy();
    expect(
      screen.queryByRole('list', { name: 'Transcript segments' }),
    ).toBeNull();
    expect(container.textContent).toContain(
      'First line of the lecture.\nSecond line of the lecture.',
    );
    expect(screen.queryByText(/\d{2}:\d{2}:\d{2}/)).toBeNull();
  });

  it('searches case-insensitively, highlights matches, reports no matches and clears', async () => {
    const segmentOne = 'The cell is the basic unit. A CELL can divide.';
    const segmentTwo = 'Another cell needs energy.';
    renderTranscript({
      transcriptReplies: [
        transcriptReply({
          segments: [
            { start_seconds: 0, end_seconds: 4, text: segmentOne },
            { start_seconds: 4, end_seconds: 7, text: segmentTwo },
          ],
        }),
      ],
    });

    await screen.findByText(segmentOne);
    const search = screen.getByLabelText('Search transcript');
    fireEvent.change(search, { target: { value: 'cell' } });

    expect(screen.getByText('3 matches found.')).toBeTruthy();
    const marks = document.querySelectorAll('mark');
    expect(Array.from(marks).map((mark) => mark.textContent)).toEqual([
      'cell',
      'CELL',
      'cell',
    ]);
    expect(
      screen.getByRole('list', { name: 'Transcript segments' }).textContent,
    ).toContain(segmentOne);

    fireEvent.change(search, { target: { value: 'missing phrase' } });
    expect(
      screen.getByText('No matches found for “missing phrase”.'),
    ).toBeTruthy();
    expect(document.querySelectorAll('mark')).toHaveLength(0);
    expect(screen.getByText(segmentOne)).toBeTruthy();

    fireEvent.click(
      screen.getByRole('button', { name: 'Clear transcript search' }),
    );
    expect((search as HTMLInputElement).value).toBe('');
    expect(screen.queryByText('0 matches found.')).toBeNull();
    expect(document.querySelectorAll('mark')).toHaveLength(0);
  });

  it('renders transcript HTML-like content as escaped React text', async () => {
    const unsafeText =
      '<script>alert("x")</script> and <img src=x onerror="alert(1)"> are text.';
    const { container } = renderTranscript({
      transcriptReplies: [
        transcriptReply({ segments: [], text: unsafeText }),
      ],
    });

    await screen.findByText(/are text/);
    const search = screen.getByLabelText('Search transcript');
    fireEvent.change(search, { target: { value: '<script>' } });

    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    const marks = document.querySelectorAll('mark');
    expect(marks).toHaveLength(1);
    expect(marks[0]?.textContent).toBe('<script>');
    expect(container.textContent).toContain(unsafeText);
  });

  it('copies the complete original transcript without timestamps and only confirms after clipboard success', async () => {
    let resolveCopy!: () => void;
    const writeText = vi.fn(
      (_text: string) =>
        new Promise<void>((resolve) => {
          resolveCopy = resolve;
        }),
    );
    setClipboard(writeText);
    renderTranscript();
    await screen.findByText('Cells are the basic units of life.');

    fireEvent.change(screen.getByLabelText('Search transcript'), {
      target: { value: 'structured' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Copy transcript' }));

    expect(
      await screen.findByRole('button', { name: 'Copying…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.queryByText('Transcript copied to clipboard.')).toBeNull();

    await act(async () => {
      resolveCopy();
      await Promise.resolve();
    });

    expect(
      await screen.findByText('Transcript copied to clipboard.'),
    ).toBeTruthy();
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(
      'Cells are the basic units of life.\n\nThey contain specialized structures.',
    );
    const copiedText = String(writeText.mock.calls[0]?.[0]);
    expect(copiedText).not.toMatch(/\d{2}:\d{2}:\d{2}/);
    expect(screen.getByRole('button', { name: 'Copied' })).toBeTruthy();
  });

  it('shows a clear error when the clipboard operation fails', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('Permission denied'));
    setClipboard(writeText);
    renderTranscript();
    await screen.findByText('Cells are the basic units of life.');

    fireEvent.click(screen.getByRole('button', { name: 'Copy transcript' }));

    expect(
      await screen.findByText(
        /Could not copy the transcript\. Check your browser clipboard permission/,
      ),
    ).toBeTruthy();
    expect(screen.queryByText('Transcript copied to clipboard.')).toBeNull();
    expect(
      screen.getByRole('button', { name: 'Copy transcript' }),
    ).toBeTruthy();
  });

  it('shows the real processing state instead of a transcript when audio is awaiting upload or processing is active or failed', async () => {
    const first = renderTranscript({
      lectureStatus: 'awaiting_upload',
      processingReplies: [processingReply('awaiting_upload')],
    });

    expect(await screen.findByText('No transcript yet')).toBeTruthy();
    expect(first.transcriptCalls()).toBe(0);
    first.unmount();

    const second = renderTranscript({
      lectureStatus: 'transcribing',
      processingReplies: [processingReply('transcribing')],
    });

    expect(
      await screen.findByText('Transcript is not available yet'),
    ).toBeTruthy();
    expect(
      screen.getByText(/Current processing state: Transcribing/),
    ).toBeTruthy();
    expect(
      screen.getByText('Converting your lecture audio into text.'),
    ).toBeTruthy();
    expect(second.transcriptCalls()).toBe(0);
    second.unmount();

    const third = renderTranscript({
      lectureStatus: 'failed',
      processingReplies: [processingReply('failed')],
      transcriptReplies: [
        transcriptError(404, 'not_found', 'Transcript not found.'),
      ],
    });

    expect(await screen.findByText('Transcript unavailable')).toBeTruthy();
    expect(
      screen.getByText(/The Lecture processing section above shows the failure details/),
    ).toBeTruthy();
    expect(screen.queryByText(/Could not load the transcript/)).toBeNull();
    expect(screen.queryByText('Saved transcript')).toBeNull();
    expect(third.transcriptCalls()).toBe(1);
  });

  it('keeps a saved transcript readable when notes generation fails', async () => {
    const { transcriptCalls } = renderTranscript({
      lectureStatus: 'failed',
      processingReplies: [processingReply('failed')],
      transcriptReplies: [transcriptReply()],
    });

    expect(
      await screen.findByText('Transcript saved; notes generation failed'),
    ).toBeTruthy();
    expect(
      screen.getByText(/Transcription succeeded and your transcript is saved/),
    ).toBeTruthy();
    expect(
      screen.getByText(/Notes generation failed, so notes are not available/),
    ).toBeTruthy();
    expect(
      await screen.findByText('Cells are the basic units of life.'),
    ).toBeTruthy();
    expect(
      screen.getByRole('list', { name: 'Transcript segments' }),
    ).toBeTruthy();
    expect(screen.getByText('Saved transcript')).toBeTruthy();
    expect(screen.queryByText('Available')).toBeNull();
    expect(screen.queryByText('Ready')).toBeNull();
    expect(transcriptCalls()).toBe(1);
  });

  it('refreshes processing status after a 409 processing-incomplete response without retrying the transcript in a loop', async () => {
    const { processingCalls, transcriptCalls, queryClient } = renderTranscript({
      lectureStatus: 'ready',
      processingReplies: [
        processingReply('ready'),
        processingReply('transcribing'),
      ],
      transcriptReplies: [
        transcriptError(
          409,
          'processing_not_complete',
          'Lecture processing is not complete.',
        ),
      ],
    });

    await waitFor(() => {
      expect(processingCalls()).toBeGreaterThanOrEqual(2);
    });
    await waitFor(() => {
      expect(
        queryClient.getQueryData(lectureKeys.processing(lectureId)),
      ).toMatchObject({ processing_status: 'transcribing' });
    });

    expect(
      await screen.findByText(/Current processing state: Transcribing/),
    ).toBeTruthy();
    expect(
      screen.getByText('Transcript is not available yet'),
    ).toBeTruthy();
    expect(
      screen.queryByText('Lecture processing is not complete.'),
    ).toBeNull();
    expect(transcriptCalls()).toBe(1);
    expect(processingCalls()).toBeGreaterThanOrEqual(2);
  });

  it('loads the transcript automatically when processing transitions to ready', async () => {
    const { queryClient, transcriptCalls } = renderTranscript({
      lectureStatus: 'transcribing',
      processingReplies: [
        processingReply('transcribing'),
        processingReply('ready'),
      ],
    });

    expect(
      await screen.findByText('Transcript is not available yet'),
    ).toBeTruthy();
    expect(transcriptCalls()).toBe(0);

    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: lectureKeys.processing(lectureId),
      });
    });

    expect(
      await screen.findByText('Cells are the basic units of life.'),
    ).toBeTruthy();
    expect(transcriptCalls()).toBe(1);
  });

  it('shows a network error with a manual retry for the transcript', async () => {
    const { transcriptCalls } = renderTranscript({
      transcriptReplies: [
        new TypeError('Failed to fetch'),
        new TypeError('Failed to fetch'),
        transcriptReply(),
      ],
    });

    const retryButton = await screen.findByRole(
      'button',
      { name: 'Try again' },
      { timeout: 3000 },
    );
    expect(screen.getByText(/Could not connect to the ClassSathi API/)).toBeTruthy();
    expect(transcriptCalls()).toBe(2);

    fireEvent.click(retryButton);

    expect(
      await screen.findByText('Cells are the basic units of life.'),
    ).toBeTruthy();
    expect(transcriptCalls()).toBe(3);
  });

  it('shows an unavailable state for 404 and can check again when processing is ready', async () => {
    const { transcriptCalls } = renderTranscript({
      transcriptReplies: [
        transcriptError(404, 'not_found', 'Transcript not found.'),
        transcriptReply(),
      ],
    });

    expect(
      await screen.findByText('No transcript is available for this lecture'),
    ).toBeTruthy();
    expect(screen.queryByText(/Could not load the transcript/)).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));

    expect(
      await screen.findByText('Cells are the basic units of life.'),
    ).toBeTruthy();
    expect(transcriptCalls()).toBe(2);
  });

  it('highlights and focuses the matching transcript segment for a note source reference', async () => {
    const scrollIntoView = vi.fn();
    const originalScrollIntoView = HTMLElement.prototype.scrollIntoView;
    HTMLElement.prototype.scrollIntoView = scrollIntoView;

    try {
      renderTranscript({
        focusSource: {
          start_seconds: 3.2,
          end_seconds: 6.4,
          requestId: 1,
        },
      });

      await screen.findByText('Cells are the basic units of life.');
      const segments = screen.getByRole('list', {
        name: 'Transcript segments',
      });
      const items = within(segments).getAllByRole('listitem');

      await waitFor(() => {
        expect(items[1]?.getAttribute('aria-current')).toBe('true');
      });
      expect(items[0]?.getAttribute('aria-current')).toBeNull();
      expect(
        within(items[1]!).getByText('Selected source reference.'),
      ).toBeTruthy();
      expect(scrollIntoView).toHaveBeenCalled();
    } finally {
      HTMLElement.prototype.scrollIntoView = originalScrollIntoView;
    }
  });

  it('ignores a source reference that does not match any transcript segment', async () => {
    renderTranscript({
      focusSource: {
        start_seconds: 20,
        end_seconds: 25,
        requestId: 2,
      },
    });

    await screen.findByText('Cells are the basic units of life.');
    const segments = screen.getByRole('list', {
      name: 'Transcript segments',
    });
    const items = within(segments).getAllByRole('listitem');
    expect(items[0]?.getAttribute('aria-current')).toBeNull();
    expect(items[1]?.getAttribute('aria-current')).toBeNull();
  });

  it('removes a cached transcript when processing moves away from ready to prevent stale reuse', async () => {
    const { queryClient } = renderTranscript({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
      ],
    });
    await screen.findByText('Cells are the basic units of life.');
    expect(queryClient.getQueryData(lectureKeys.transcript(lectureId))).toBeTruthy();

    await act(async () => {
      await queryClient.invalidateQueries({
        queryKey: lectureKeys.processing(lectureId),
      });
    });

    await waitFor(() => {
      expect(
        queryClient.getQueryData(lectureKeys.transcript(lectureId)),
      ).toBeUndefined();
    });
    expect(
      await screen.findByText('Transcript is not available yet'),
    ).toBeTruthy();
  });
});
