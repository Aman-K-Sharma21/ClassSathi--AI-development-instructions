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
import type {
  Lecture,
  LectureProcessing,
  LectureProcessingStatus as ProcessingStatus,
} from '../types';
import { LectureProcessingStatus } from './LectureProcessingStatus';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';

const baseLecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: null,
  processing_status: 'queued',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
};

function processing(
  status: ProcessingStatus,
  attempt = 1,
): LectureProcessing {
  return {
    lecture_id: lectureId,
    processing_status: status,
    processing_stage:
      status === 'queued'
        ? 'queued'
        : status === 'ready'
          ? 'notes_complete'
          : status,
    processing_attempt: status === 'awaiting_upload' ? 0 : attempt,
    processing_updated_at: '2026-12-28T12:00:00Z',
    error:
      status === 'failed'
        ? { code: 'processing_failed', message: 'Lecture processing failed.' }
        : null,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function renderStatus(
  lectureStatus: ProcessingStatus,
  getResponses: Array<LectureProcessing | Error>,
  onRetry?: () => Promise<Response> | Response,
) {
  let getIndex = 0;
  const retryMock = vi.fn(
    (_input: RequestInfo | URL, _init?: RequestInit) => {
      if (!onRetry) {
        throw new Error('Unexpected retry request');
      }
      return Promise.resolve(onRetry());
    },
  );
  const fetchMock = vi.fn(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      const method = init?.method ?? 'GET';

      if (
        method === 'GET' &&
        url.pathname.endsWith(`/lectures/${lectureId}/processing`)
      ) {
        const next = getResponses[Math.min(getIndex, getResponses.length - 1)];
        getIndex += 1;
        if (!next) {
          return Promise.reject(new Error('No processing response'));
        }
        if (next instanceof Error) {
          return Promise.reject(next);
        }
        return Promise.resolve(jsonResponse({ data: next }));
      }

      if (
        method === 'POST' &&
        url.pathname.endsWith(`/lectures/${lectureId}/processing/retry`)
      ) {
        return retryMock(input, init);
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
      <LectureProcessingStatus
        lecture={{ ...baseLecture, processing_status: lectureStatus }}
      />
    </QueryClientProvider>,
  );

  return { fetchMock, retryMock, queryClient, ...view };
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LectureProcessingStatus', () => {
  it.each([
    [
      'awaiting_upload',
      'Awaiting upload',
      'Upload a recording to start processing.',
      [],
    ],
    [
      'queued',
      'Queued',
      'Your recording is waiting to be processed.',
      ['Queued'],
    ],
    [
      'transcribing',
      'Transcribing',
      'Converting your lecture audio into text.',
      ['Queued', 'Transcribing'],
    ],
    [
      'generating_notes',
      'Generating notes',
      'Preparing your learning materials.',
      ['Queued', 'Transcribing', 'Generating notes'],
    ],
    [
      'indexing',
      'Indexing',
      'Organising lecture content for contextual learning.',
      ['Queued', 'Transcribing', 'Generating notes', 'Indexing lecture content'],
    ],
    [
      'ready',
      'Ready',
      'Your lecture is ready.',
      ['Queued', 'Transcribing', 'Generating notes', 'Ready'],
    ],
    [
      'failed',
      'Failed',
      'Processing could not be completed.',
      ['Failed'],
    ],
  ] as const)(
    'renders the documented %s state with its real stage and no fake progress',
    async (status, label, message, timelineLabels) => {
      renderStatus(status, [processing(status, 2)]);

      expect(await screen.findByText(message)).toBeTruthy();
      expect(
        await screen.findByText(
          `Attempt ${status === 'awaiting_upload' ? 0 : 2}`,
        ),
      ).toBeTruthy();

      const region = screen.getByRole('status');
      expect(region.textContent).toContain(label);

      const timeline = screen.queryByRole('list', {
        name: 'Processing timeline',
      });

      if (timelineLabels.length === 0) {
        expect(timeline).toBeNull();
      } else {
        expect(timeline).not.toBeNull();
        const items = screen.getAllByRole('listitem');
        expect(items.map((item) => item.textContent)).toEqual(
          timelineLabels.map((timelineLabel, index) => {
            const stateLabel =
              status === 'failed'
                ? 'Failed'
                : status === 'ready' ||
                    index < timelineLabels.length - 1
                  ? 'Completed'
                  : 'In progress';
            return `${timelineLabel}${stateLabel}`;
          }),
        );
      }

      if (status === 'failed') {
        expect(
          screen.getByRole('button', { name: 'Retry processing' }),
        ).toBeTruthy();
        expect(screen.getByText('Lecture processing failed.')).toBeTruthy();
        expect(
          screen.getByText(/The server decides whether this failed job/),
        ).toBeTruthy();
      } else {
        expect(
          screen.queryByRole('button', { name: 'Retry processing' }),
        ).toBeNull();
        expect(
          screen.queryByText(/The server decides whether this failed job/),
        ).toBeNull();
      }

      if (status === 'transcribing') {
        expect(screen.queryByText('Generating notes')).toBeNull();
      }
      if (status === 'queued') {
        expect(screen.queryByText('Indexing')).toBeNull();
        expect(screen.queryByText(/75%|90%/)).toBeNull();
      }
    },
  );

  it('keeps the last known state and warns when a status refresh fails', async () => {
    renderStatus('queued', [new TypeError('Failed to fetch')]);

    expect(
      await screen.findByText(/Could not check the latest processing status/),
    ).toBeTruthy();
    expect(
      screen.getByText('Your recording is waiting to be processed.'),
    ).toBeTruthy();
    expect(screen.queryByText('Processing could not be completed.')).toBeNull();
    expect(screen.getByText(/Queued \(last known state\)/)).toBeTruthy();
  });

  it('does not claim success before the retry request responds', async () => {
    const pending = deferredResponse();
    const { retryMock } = renderStatus(
      'failed',
      [processing('failed', 3)],
      () => pending.promise,
    );

    const retryButton = await screen.findByRole('button', {
      name: 'Retry processing',
    });
    fireEvent.click(retryButton);

    expect(
      await screen.findByRole('button', { name: 'Retrying…' }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Retrying…' }));
    expect(retryMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/Retry accepted/)).toBeNull();
    expect(screen.getByText('Lecture processing failed.')).toBeTruthy();

    await act(async () => {
      pending.resolve(jsonResponse({ data: processing('queued') }, 202));
    });

    expect(
      await screen.findByText(/Retry accepted\. The lecture is queued/),
    ).toBeTruthy();
    expect(
      screen.getByText('Your recording is waiting to be processed.'),
    ).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Retry processing' })).toBeNull();

    const call = retryMock.mock.calls[0]!;
    const url = String(call[0]);
    const init = call[1] ?? {};
    expect(url).toContain(
      `/api/v1/lectures/${lectureId}/processing/retry`,
    );
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({});
  });

  it('shows the backend conflict message after a rejected retry without claiming success', async () => {
    const { queryClient, fetchMock } = renderStatus(
      'failed',
      [processing('failed', 3), processing('failed', 3)],
      () =>
        jsonResponse(
          {
            error: {
              code: 'processing_not_retryable',
              message: 'This lecture cannot be retried yet.',
              details: null,
              request_id: 'req_retry_conflict',
            },
          },
          409,
        ),
    );

    fireEvent.click(
      await screen.findByRole('button', { name: 'Retry processing' }),
    );

    expect(
      await screen.findByText(/This lecture cannot be retried yet/),
    ).toBeTruthy();
    expect(screen.getByText(/Request ID: req_retry_conflict/)).toBeTruthy();
    expect(screen.queryByText(/Retry accepted/)).toBeNull();
    expect(screen.getByText('Lecture processing failed.')).toBeTruthy();
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Retry processing' }),
      ).toHaveProperty('disabled', false);
    });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(queryClient.getQueryData(['lectures', 'processing', lectureId])).toMatchObject({
      processing_status: 'failed',
    });
  });
});
