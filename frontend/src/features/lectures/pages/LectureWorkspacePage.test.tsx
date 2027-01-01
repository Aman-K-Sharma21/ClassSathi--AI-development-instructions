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
import {
  MemoryRouter,
  Route,
  Routes,
} from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Subject } from '@/features/subjects/types';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import { FakeXMLHttpRequest } from '@/test/fakeXhr';
import type { Lecture, LectureAudioUploadResult } from '../types';
import { LectureWorkspacePage } from './LectureWorkspacePage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';

const subject: Subject = {
  id: subjectId,
  name: 'Biology',
  description: 'Cell biology and tissues',
  color: '#14B8A6',
  created_at: '2026-12-20T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

const lecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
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

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });

  return { promise, resolve };
}

function renderWorkspace() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[`/lectures/${lectureId}`]}>
          <Routes>
            <Route
              path="/lectures/:lectureId"
              element={<LectureWorkspacePage />}
            />
            <Route
              path="/subjects/:subjectId/lectures"
              element={<div>Subject lectures route</div>}
            />
            <Route path="/subjects" element={<div>Subjects route</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

function callsFor(
  fetchMock: { mock: { calls: ReadonlyArray<unknown> } },
  pathSuffix: string,
  method?: string,
): Array<{ url: URL; init: RequestInit }> {
  return (
    fetchMock.mock.calls as Array<
      [RequestInfo | URL, RequestInit | undefined]
    >
  )
    .map(([input, init]) => ({
      url: new URL(String(input)),
      init: init ?? {},
    }))
    .filter(
      ({ url, init }) =>
        url.pathname.endsWith(pathSuffix) &&
        (!method || (init.method ?? 'GET') === method),
    );
}

afterEach(() => {
  FakeXMLHttpRequest.reset();
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LectureWorkspacePage', () => {
  it('loads the real lecture, shows its title and navigates back to the subject', async () => {
    const lectureDeferred = deferredResponse();
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}`)
        ) {
          return lectureDeferred.promise;
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}/processing`)
        ) {
          return Promise.resolve(
            jsonResponse({
              data: {
                lecture_id: lectureId,
                processing_status: 'awaiting_upload',
                processing_stage: null,
                processing_attempt: 0,
                processing_updated_at: null,
                error: null,
              },
            }),
          );
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}/notes`)
        ) {
          return Promise.resolve(
            jsonResponse({
              data: {
                items: [],
                pagination: { limit: 5, offset: 0, total: 0 },
              },
            }),
          );
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/subjects/${subjectId}`)
        ) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderWorkspace();

    expect(
      screen.getByRole('status', { name: 'Loading lecture' }),
    ).toBeTruthy();

    lectureDeferred.resolve(jsonResponse({ data: lecture }));

    expect(
      await screen.findByRole('heading', { name: 'Cell structure' }),
    ).toBeTruthy();

    const subjectLink = await screen.findByRole('link', {
      name: 'Biology',
    });
    expect(subjectLink.getAttribute('href')).toBe(
      `/subjects/${subjectId}/lectures`,
    );

    const breadcrumb = screen.getByRole('navigation', {
      name: 'Breadcrumb',
    });
    expect(
      within(breadcrumb).getByRole('link', { name: 'Subjects' }).getAttribute(
        'href',
      ),
    ).toBe('/subjects');

    const backLinks = screen.getAllByRole('link', {
      name: 'Back to subject',
    });
    expect(backLinks.length).toBeGreaterThanOrEqual(1);
    for (const link of backLinks) {
      expect(link.getAttribute('href')).toBe(
        `/subjects/${subjectId}/lectures`,
      );
    }

    expect(screen.getByText('Week 1 overview')).toBeTruthy();
    expect(
      screen.getByRole('heading', {
        name: 'Transcript and notes',
      }),
    ).toBeTruthy();
    expect(
      screen.getByText(
        /Follow processing, read the transcript, generate AI notes/,
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole('heading', { name: 'Notes and summaries' }),
    ).toBeTruthy();
    expect(
      screen.getByRole('heading', { name: 'Transcript' }),
    ).toBeTruthy();
    expect(screen.getAllByText('Awaiting upload').length).toBeGreaterThanOrEqual(
      1,
    );
    expect(screen.getByText('Not set')).toBeTruthy();
    expect(
      screen.getByRole('heading', { name: 'Lecture processing' }),
    ).toBeTruthy();
    expect(
      await screen.findByText('Upload a recording to start processing.'),
    ).toBeTruthy();
    expect(
      screen.getByRole('heading', { name: 'Lecture audio' }),
    ).toBeTruthy();
    expect(
      screen.getByRole('button', { name: 'Browse files' }),
    ).toBeTruthy();
    expect(
      screen.getByRole('button', { name: 'Upload recording' }),
    ).toBeTruthy();

    const lectureRequests = callsFor(
      fetchMock,
      `/lectures/${lectureId}`,
      'GET',
    );
    expect(lectureRequests).toHaveLength(1);
    expect(lectureRequests[0]?.url.toString()).toBe(
      `${API_BASE_URL}/lectures/${lectureId}`,
    );
    expect(
      new Headers(lectureRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}`, 'GET'),
      ).toHaveLength(1);
    });

    fireEvent.click(backLinks[0]!);

    expect(
      await screen.findByText('Subject lectures route'),
    ).toBeTruthy();
  });

  it('shows a not-found state when the lecture cannot be loaded', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}`)
        ) {
          return Promise.resolve(
            errorResponse(404, 'not_found', 'Lecture not found.'),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderWorkspace();

    expect(
      await screen.findByRole('heading', { name: 'Lecture not found' }),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'This lecture does not exist or is not available to your account.',
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Back to subjects' }).getAttribute(
        'href',
      ),
    ).toBe('/subjects');
    expect(
      callsFor(fetchMock, `/subjects/${subjectId}`, 'GET'),
    ).toHaveLength(0);
  });

  it('shows a network error and retries the lecture request', async () => {
    let lectureAttempts = 0;
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}`)
        ) {
          lectureAttempts += 1;
          if (lectureAttempts <= 2) {
            return Promise.reject(new TypeError('Failed to fetch'));
          }
          return Promise.resolve(jsonResponse({ data: lecture }));
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/subjects/${subjectId}`)
        ) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderWorkspace();

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Could not load this lecture' },
        { timeout: 3000 },
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Could not connect to the ClassSathi API. Check your connection and try again.',
      ),
    ).toBeTruthy();
    expect(lectureAttempts).toBe(2);

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(
      await screen.findByRole('heading', { name: 'Cell structure' }),
    ).toBeTruthy();
    expect(lectureAttempts).toBe(3);
  });

  it('starts processing-status tracking after a successful audio upload', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXMLHttpRequest);
    let uploaded = false;
    const uploadResult: LectureAudioUploadResult = {
      lecture_id: lectureId,
      audio: {
        display_name: 'lecture.mp3',
        content_type: 'audio/mpeg',
        size_bytes: 1024,
        duration_seconds: 60,
        uploaded_at: '2026-12-28T12:00:00Z',
      },
      processing_status: 'queued',
      processing_stage: 'queued',
      processing_attempt: 0,
      status_url: `/api/v1/lectures/${lectureId}/processing`,
    };
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}`)
        ) {
          return Promise.resolve(
            jsonResponse({
              data: uploaded
                ? { ...lecture, processing_status: 'queued' }
                : lecture,
            }),
          );
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}/processing`)
        ) {
          return Promise.resolve(
            jsonResponse({
              data: {
                lecture_id: lectureId,
                processing_status: uploaded ? 'queued' : 'awaiting_upload',
                processing_stage: uploaded ? 'queued' : null,
                processing_attempt: 0,
                processing_updated_at: uploaded
                  ? '2026-12-28T12:00:00Z'
                  : null,
                error: null,
              },
            }),
          );
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/lectures/${lectureId}/notes`)
        ) {
          return Promise.resolve(
            jsonResponse({
              data: {
                items: [],
                pagination: { limit: 5, offset: 0, total: 0 },
              },
            }),
          );
        }

        if (
          method === 'GET' &&
          url.pathname.endsWith(`/subjects/${subjectId}`)
        ) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderWorkspace();

    expect(
      await screen.findByRole('heading', { name: 'Cell structure' }),
    ).toBeTruthy();
    expect(
      await screen.findByText('Upload a recording to start processing.'),
    ).toBeTruthy();

    const input = screen.getByLabelText('Choose an audio file');
    fireEvent.change(input, {
      target: {
        files: [
          new File(['audio'], 'lecture.mp3', { type: 'audio/mpeg' }),
        ],
      },
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'Upload recording' }),
    );

    await waitFor(() => {
      expect(FakeXMLHttpRequest.instances).toHaveLength(1);
    });

    uploaded = true;
    await act(async () => {
      FakeXMLHttpRequest.instances[0]!.respond(202, {
        data: uploadResult,
      });
    });

    expect(
      (await screen.findAllByText('Your recording is waiting to be processed.'))
        .length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText('Processing could not be completed.')).toBeNull();

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/lectures/${lectureId}/processing`, 'GET')
          .length,
      ).toBeGreaterThanOrEqual(2);
    });
    const processingRequests = callsFor(
      fetchMock,
      `/lectures/${lectureId}/processing`,
      'GET',
    );
    for (const request of processingRequests) {
      expect(
        new Headers(request.init.headers).get('Authorization'),
      ).toBe('Bearer test-access-token');
    }
    expect(FakeXMLHttpRequest.instances).toHaveLength(1);
  });
});
