import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import {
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
import {
  PROCESSING_EDIT_MESSAGE,
  PROCESSING_LOCK_HINT,
} from '../lib/lectureValidation';
import type { Lecture } from '../types';
import { SubjectLecturesPage } from './SubjectLecturesPage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const localRecordedInput = '2026-12-23T14:30';
const recordedIso = new Date(2026, 11, 23, 14, 30, 0, 0).toISOString();

const subject: Subject = {
  id: subjectId,
  name: 'Biology',
  description: 'Cell biology and tissues',
  color: '#14B8A6',
  created_at: '2026-12-20T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

const lectureA: Lecture = {
  id: '44444444-4444-4444-8444-444444444444',
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: recordedIso,
  processing_status: 'awaiting_upload',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
};

const lectureB: Lecture = {
  id: '55555555-5555-4555-8555-555555555555',
  subject_id: subjectId,
  title: 'Membrane transport',
  description: null,
  recorded_at: null,
  processing_status: 'transcribing',
  created_at: '2026-12-23T10:05:00Z',
  updated_at: '2026-12-23T10:05:00Z',
};

const activeLecture: Lecture = {
  ...lectureB,
  title: 'Active lecture',
};

function makeLecture(index: number): Lecture {
  return {
    ...lectureA,
    id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    title: `Lecture ${index}`,
    description: `Description ${index}`,
    recorded_at: null,
  };
}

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
  details: unknown = null,
): Response {
  return jsonResponse(
    {
      error: {
        code,
        message,
        details,
        request_id: 'req_test',
      },
    },
    status,
  );
}

function listResponse(
  items: Lecture[],
  pagination?: Partial<{ limit: number; offset: number; total: number }>,
): Response {
  return jsonResponse({
    data: {
      items,
      pagination: {
        limit: 9,
        offset: 0,
        total: items.length,
        ...pagination,
      },
    },
  });
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((res) => {
    resolve = res;
  });

  return { promise, resolve };
}

function isSubjectDetail(url: URL): boolean {
  return url.pathname.endsWith(`/subjects/${subjectId}`);
}

function isLectureCollection(url: URL): boolean {
  return url.pathname.endsWith(`/subjects/${subjectId}/lectures`);
}

function renderPage() {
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
        <MemoryRouter
          initialEntries={[`/subjects/${subjectId}/lectures`]}
        >
          <Routes>
            <Route
              path="/subjects/:subjectId/lectures"
              element={<SubjectLecturesPage />}
            />
            <Route path="/subjects" element={<div>Subjects route</div>} />
            <Route
              path="/lectures/:lectureId"
              element={<div>Lecture workspace route</div>}
            />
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
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('SubjectLecturesPage listing states', () => {
  it('shows loading, then renders subject context, real statuses and workspace links', async () => {
    const lecturesDeferred = deferredResponse();
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return lecturesDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderPage();

    expect(
      screen.getByRole('status', { name: 'Loading lectures' }),
    ).toBeTruthy();

    lecturesDeferred.resolve(
      listResponse([lectureA, lectureB], { total: 2 }),
    );

    expect(
      await screen.findByRole('heading', { name: 'Biology' }),
    ).toBeTruthy();

    expect(screen.getByText('Cell biology and tissues')).toBeTruthy();
    expect(screen.getByText('2 lectures')).toBeTruthy();

    const breadcrumb = screen.getByRole('navigation', {
      name: 'Breadcrumb',
    });
    expect(breadcrumb.textContent).toContain('Biology');
    expect(
      within(breadcrumb).getByRole('link', { name: 'Subjects' }).getAttribute(
        'href',
      ),
    ).toBe('/subjects');

    const titleLink = await screen.findByRole('link', {
      name: 'Cell structure',
    });
    expect(titleLink.getAttribute('href')).toBe(
      `/lectures/${lectureA.id}`,
    );

    const workspaceLinks = screen.getAllByRole('link', {
      name: 'Open workspace',
    });
    expect(workspaceLinks).toHaveLength(2);
    expect(workspaceLinks[0]?.getAttribute('href')).toBe(
      `/lectures/${lectureA.id}`,
    );
    expect(workspaceLinks[1]?.getAttribute('href')).toBe(
      `/lectures/${lectureB.id}`,
    );

    expect(screen.getByText('Week 1 overview')).toBeTruthy();
    expect(screen.getByText('No description added yet.')).toBeTruthy();
    expect(screen.getByText('Awaiting upload')).toBeTruthy();
    expect(screen.getByText('Transcribing')).toBeTruthy();
    expect(screen.getByText('No recording date')).toBeTruthy();
    expect(screen.getByText(PROCESSING_LOCK_HINT)).toBeTruthy();
    expect(
      screen.getByRole('button', { name: 'Edit Membrane transport' }),
    ).toHaveProperty('disabled', true);
    expect(
      screen.getByRole('button', { name: 'Delete Membrane transport' }),
    ).toHaveProperty('disabled', false);

    const subjectRequests = callsFor(
      fetchMock,
      `/subjects/${subjectId}`,
      'GET',
    );
    const listRequests = callsFor(
      fetchMock,
      `/subjects/${subjectId}/lectures`,
      'GET',
    );

    expect(subjectRequests).toHaveLength(1);
    expect(listRequests).toHaveLength(1);
    expect(listRequests[0]?.url.searchParams.get('limit')).toBe('9');
    expect(listRequests[0]?.url.searchParams.get('offset')).toBe('0');
    expect(
      new Headers(listRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
  });

  it('shows the empty state and opens the create dialog from it', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([], { total: 0 }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(
      await screen.findByRole('heading', {
        name: 'No lectures in Biology yet',
      }),
    ).toBeTruthy();
    expect(screen.getByText('0 lectures')).toBeTruthy();
    expect(
      screen.queryByRole('link', { name: 'Open workspace' }),
    ).toBeNull();

    fireEvent.click(
      screen.getByRole('button', { name: 'Add your first lecture' }),
    );

    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByRole('heading', { name: 'Create lecture' }),
    ).toBeTruthy();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
  });

  it('shows a list error and retries the lectures request', async () => {
    let lectureAttempts = 0;
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          lectureAttempts += 1;
          if (lectureAttempts <= 2) {
            return Promise.reject(new TypeError('Failed to fetch'));
          }
          return Promise.resolve(listResponse([lectureA], { total: 1 }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Could not load lectures' },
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

  it('shows a clear not-found state when the subject is unavailable', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (
          method === 'GET' &&
          (isSubjectDetail(url) || isLectureCollection(url))
        ) {
          return Promise.resolve(
            errorResponse(404, 'not_found', 'Lecture not found.'),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(
      await screen.findByRole('heading', { name: 'Subject not found' }),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'This subject does not exist or is not available to your account.',
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Back to subjects' }).getAttribute(
        'href',
      ),
    ).toBe('/subjects');
    expect(
      screen.queryByRole('button', { name: 'Add lecture' }),
    ).toBeNull();
  });

  it('loads the next lecture page with limit and offset', async () => {
    const firstPage = Array.from({ length: 9 }, (_, index) =>
      makeLecture(index + 1),
    );
    const lastLecture = makeLecture(10);

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          const offset = Number(url.searchParams.get('offset') ?? '0');

          if (offset === 9) {
            return Promise.resolve(
              listResponse([lastLecture], {
                limit: 9,
                offset: 9,
                total: 10,
              }),
            );
          }

          return Promise.resolve(
            listResponse(firstPage, {
              limit: 9,
              offset: 0,
              total: 10,
            }),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(
      await screen.findByRole('heading', { name: 'Lecture 1' }),
    ).toBeTruthy();

    const pagination = screen.getByRole('navigation', {
      name: 'Lectures pagination',
    });
    expect(pagination.textContent).toContain(
      'Showing 1–9 of 10 lectures',
    );

    fireEvent.click(within(pagination).getByRole('button', { name: 'Next' }));

    expect(
      await screen.findByRole('heading', { name: 'Lecture 10' }),
    ).toBeTruthy();
    expect(pagination.textContent).toContain(
      'Showing 10–10 of 10 lectures',
    );

    const listRequests = callsFor(
      fetchMock,
      `/subjects/${subjectId}/lectures`,
      'GET',
    );
    expect(
      listRequests.map((request) => request.url.searchParams.get('offset')),
    ).toEqual(['0', '9']);
    expect(
      within(pagination).getByRole('button', { name: 'Next' }),
    ).toHaveProperty('disabled', true);
    expect(
      within(pagination).getByRole('button', { name: 'Previous' }),
    ).toHaveProperty('disabled', false);
  });
});

describe('SubjectLecturesPage create flow', () => {
  it('validates lecture fields before sending a create request', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([], { total: 0 }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    await screen.findByRole('heading', {
      name: 'No lectures in Biology yet',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add lecture' }));

    const dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    );
    expect(within(dialog).getByText('Enter a lecture title.')).toBeTruthy();

    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: 'x'.repeat(201) },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    );
    expect(
      within(dialog).getByText(
        'Lecture title must be 200 characters or fewer.',
      ),
    ).toBeTruthy();

    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: 'Cell structure' },
    });
    fireEvent.change(within(dialog).getByLabelText(/Description/), {
      target: { value: 'x'.repeat(5001) },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    );
    expect(
      within(dialog).getByText(
        'Description must be 5,000 characters or fewer.',
      ),
    ).toBeTruthy();

    expect(
      callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'POST'),
    ).toHaveLength(0);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
  });

  it('creates a lecture with UTC time, prevents duplicates, closes after success and refreshes the list', async () => {
    let lectures: Lecture[] = [];
    let postBody: unknown = null;
    const postDeferred = deferredResponse();
    const created: Lecture = {
      ...lectureA,
      id: '66666666-6666-4666-8666-666666666666',
      title: 'Cell structure',
      description: 'Week 1 overview',
      recorded_at: recordedIso,
    };

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(
            listResponse(lectures, { total: lectures.length }),
          );
        }

        if (method === 'POST' && isLectureCollection(url)) {
          postBody = JSON.parse(String(init?.body));
          return postDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderPage();

    await screen.findByRole('heading', {
      name: 'No lectures in Biology yet',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add lecture' }));

    const dialog = await screen.findByRole('dialog');

    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: '  Cell structure  ' },
    });
    fireEvent.change(within(dialog).getByLabelText(/Description/), {
      target: { value: '  Week 1 overview  ' },
    });
    fireEvent.change(within(dialog).getByLabelText(/Recording date/), {
      target: { value: localRecordedInput },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    );

    await waitFor(() => {
      expect(postBody).not.toBeNull();
    });

    expect(postBody).toEqual({
      title: 'Cell structure',
      description: 'Week 1 overview',
      recorded_at: recordedIso,
    });
    expect((postBody as { recorded_at: string }).recorded_at.endsWith('Z')).toBe(
      true,
    );

    const creatingButton = within(dialog).getByRole('button', {
      name: 'Creating…',
    });
    expect(creatingButton).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/Lecture “Cell structure” created\./)).toBeNull();

    fireEvent.click(creatingButton);
    expect(
      callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'POST'),
    ).toHaveLength(1);

    lectures = [created];
    postDeferred.resolve(jsonResponse({ data: created }, 201));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    expect(
      await screen.findByText('Lecture “Cell structure” created.'),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', { name: 'Cell structure' }),
    ).toBeTruthy();
    expect(screen.getByText('1 lecture')).toBeTruthy();

    const postRequests = callsFor(
      fetchMock,
      `/subjects/${subjectId}/lectures`,
      'POST',
    );
    expect(postRequests).toHaveLength(1);
    expect(
      new Headers(postRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
    expect(
      postRequests[0]?.url.toString(),
    ).toBe(`${API_BASE_URL}/subjects/${subjectId}/lectures`);

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
    });
  });

  it('shows backend field errors and keeps the create dialog open', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([], { total: 0 }));
        }

        if (method === 'POST' && isLectureCollection(url)) {
          return Promise.resolve(
            errorResponse(
              422,
              'validation_error',
              'Request validation failed.',
              [
                {
                  field: 'title',
                  message: 'String should have at most 200 characters',
                  type: 'string_too_long',
                },
              ],
            ),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    await screen.findByRole('heading', {
      name: 'No lectures in Biology yet',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Add lecture' }));

    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: 'Cell structure' },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    );

    expect(
      await within(dialog).findByText(
        'String should have at most 200 characters',
      ),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        'Please check the highlighted fields and try again.',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/Lecture “Cell structure” created\./)).toBeNull();
    expect(
      within(dialog).getByRole('button', { name: 'Create lecture' }),
    ).toHaveProperty('disabled', false);
    expect(
      callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'POST'),
    ).toHaveLength(1);
  });
});

describe('SubjectLecturesPage edit flow', () => {
  it('populates the form, patches only changed fields, closes after success and refreshes caches', async () => {
    let lectures: Lecture[] = [lectureA];
    let patchBody: unknown = null;
    const patchDeferred = deferredResponse();
    const updated: Lecture = {
      ...lectureA,
      title: 'Cell structure and function',
      updated_at: '2026-12-24T11:00:00Z',
    };

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(
            listResponse(lectures, { total: lectures.length }),
          );
        }

        if (
          method === 'PATCH' &&
          url.pathname.endsWith(`/lectures/${lectureA.id}`)
        ) {
          patchBody = JSON.parse(String(init?.body));
          return patchDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderPage();

    expect(
      await screen.findByRole('heading', { name: 'Cell structure' }),
    ).toBeTruthy();
    fireEvent.click(
      screen.getByRole('button', { name: 'Edit Cell structure' }),
    );

    const dialog = await screen.findByRole('dialog');

    expect(
      within(dialog).getByRole('heading', { name: 'Edit lecture' }),
    ).toBeTruthy();
    expect(
      (within(dialog).getByLabelText('Lecture title') as HTMLInputElement)
        .value,
    ).toBe('Cell structure');
    expect(
      (within(dialog).getByLabelText(/Description/) as HTMLTextAreaElement)
        .value,
    ).toBe('Week 1 overview');
    expect(
      (
        within(dialog).getByLabelText(
          /Recording date/,
        ) as HTMLInputElement
      ).value,
    ).toBe(localRecordedInput);

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    );
    expect(
      within(dialog).getByText('Make at least one change before saving.'),
    ).toBeTruthy();
    expect(
      callsFor(fetchMock, `/lectures/${lectureA.id}`, 'PATCH'),
    ).toHaveLength(0);

    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: '  Cell structure and function  ' },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    );

    await waitFor(() => {
      expect(patchBody).not.toBeNull();
    });

    expect(patchBody).toEqual({ title: 'Cell structure and function' });
    expect(
      within(dialog).getByRole('button', { name: 'Saving…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(
      screen.queryByText(/Lecture “Cell structure and function” updated\./),
    ).toBeNull();

    lectures = [updated];
    patchDeferred.resolve(jsonResponse({ data: updated }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    expect(
      await screen.findByText(
        'Lecture “Cell structure and function” updated.',
      ),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', {
        name: 'Cell structure and function',
      }),
    ).toBeTruthy();

    const patchRequests = callsFor(
      fetchMock,
      `/lectures/${lectureA.id}`,
      'PATCH',
    );
    expect(patchRequests).toHaveLength(1);
    expect(patchRequests[0]?.url.toString()).toBe(
      `${API_BASE_URL}/lectures/${lectureA.id}`,
    );
    expect(
      new Headers(patchRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
    });
  });

  it('disables editing and explains why while processing is active', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([activeLecture], { total: 1 }));
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(
      await screen.findByRole('heading', { name: 'Active lecture' }),
    ).toBeTruthy();

    const editButton = screen.getByRole('button', {
      name: 'Edit Active lecture',
    });
    expect(editButton).toHaveProperty('disabled', true);
    expect(screen.getByText(PROCESSING_LOCK_HINT)).toBeTruthy();

    fireEvent.click(editButton);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(
      screen.getByRole('button', { name: 'Delete Active lecture' }),
    ).toHaveProperty('disabled', false);
    expect(
      callsFor(fetchMock, `/lectures/${activeLecture.id}`, 'PATCH'),
    ).toHaveLength(0);
  });

  it('shows a clear warning when the backend rejects an edit during active processing', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([lectureA], { total: 1 }));
        }

        if (
          method === 'PATCH' &&
          url.pathname.endsWith(`/lectures/${lectureA.id}`)
        ) {
          return Promise.resolve(
            errorResponse(
              409,
              'lecture_processing',
              'Lecture metadata cannot be changed during active processing.',
            ),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderPage();

    await screen.findByRole('heading', { name: 'Cell structure' });
    fireEvent.click(
      screen.getByRole('button', { name: 'Edit Cell structure' }),
    );

    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByLabelText('Lecture title'), {
      target: { value: 'Cell structure and function' },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    );

    expect(
      await within(dialog).findByText(PROCESSING_EDIT_MESSAGE),
    ).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(
      screen.queryByText(/Lecture “Cell structure and function” updated\./),
    ).toBeNull();
    expect(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    ).toHaveProperty('disabled', false);
    expect(
      callsFor(fetchMock, `/lectures/${lectureA.id}`, 'PATCH'),
    ).toHaveLength(1);
  });
});

describe('SubjectLecturesPage delete flow', () => {
  it('requires explicit confirmation and removes the lecture only after a successful 204 delete', async () => {
    let lectures: Lecture[] = [lectureA];
    const deleteDeferred = deferredResponse();

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(
            listResponse(lectures, { total: lectures.length }),
          );
        }

        if (
          method === 'DELETE' &&
          url.pathname.endsWith(`/lectures/${lectureA.id}`)
        ) {
          return deleteDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderPage();

    await screen.findByRole('heading', { name: 'Cell structure' });
    fireEvent.click(
      screen.getByRole('button', { name: 'Delete Cell structure' }),
    );

    let dialog = await screen.findByRole('dialog');

    expect(
      within(dialog).getByRole('heading', {
        name: 'Delete “Cell structure”?',
      }),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        /Deleting this lecture removes its stored audio, transcript, notes, quizzes, flashcards, tutor conversations, and transcription records/,
      ),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        /Revision plan tasks that reference this lecture are kept without the lecture link/,
      ),
    ).toBeTruthy();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(
      callsFor(fetchMock, `/lectures/${lectureA.id}`, 'DELETE'),
    ).toHaveLength(0);
    expect(screen.getByRole('heading', { name: 'Cell structure' })).toBeTruthy();

    fireEvent.click(
      screen.getByRole('button', { name: 'Delete Cell structure' }),
    );
    dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Delete lecture' }),
    );

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/lectures/${lectureA.id}`, 'DELETE'),
      ).toHaveLength(1);
    });

    expect(
      within(dialog).getByRole('button', { name: 'Deleting…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/Lecture “Cell structure” deleted\./)).toBeNull();

    lectures = [];
    deleteDeferred.resolve(new Response(null, { status: 204 }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });

    expect(
      await screen.findByText('Lecture “Cell structure” deleted.'),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', {
        name: 'No lectures in Biology yet',
      }),
    ).toBeTruthy();

    const deleteRequests = callsFor(
      fetchMock,
      `/lectures/${lectureA.id}`,
      'DELETE',
    );
    expect(deleteRequests).toHaveLength(1);
    expect(deleteRequests[0]?.url.toString()).toBe(
      `${API_BASE_URL}/lectures/${lectureA.id}`,
    );
    expect(deleteRequests[0]?.init.body).toBeUndefined();
    expect(
      new Headers(deleteRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}/lectures`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
      expect(
        callsFor(fetchMock, `/subjects/${subjectId}`, 'GET').length,
      ).toBeGreaterThanOrEqual(2);
    });
  });

  it('shows a storage cleanup failure and keeps the lecture in the UI', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && isSubjectDetail(url)) {
          return Promise.resolve(jsonResponse({ data: subject }));
        }

        if (method === 'GET' && isLectureCollection(url)) {
          return Promise.resolve(listResponse([lectureA], { total: 1 }));
        }

        if (
          method === 'DELETE' &&
          url.pathname.endsWith(`/lectures/${lectureA.id}`)
        ) {
          return Promise.resolve(
            errorResponse(
              503,
              'storage_unavailable',
              'Lecture audio cleanup is temporarily unavailable.',
            ),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    await screen.findByRole('heading', { name: 'Cell structure' });
    fireEvent.click(
      screen.getByRole('button', { name: 'Delete Cell structure' }),
    );

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Delete lecture' }),
    );

    expect(
      await within(dialog).findByText(
        'Lecture audio cleanup is temporarily unavailable.',
      ),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        'The lecture was not deleted. Try again when storage is available.',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/Lecture “Cell structure” deleted\./)).toBeNull();
    expect(
      within(dialog).getByRole('button', { name: 'Delete lecture' }),
    ).toHaveProperty('disabled', false);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(screen.getByRole('heading', { name: 'Cell structure' })).toBeTruthy();
    expect(
      callsFor(fetchMock, `/lectures/${lectureA.id}`, 'DELETE'),
    ).toHaveLength(1);
  });
});
