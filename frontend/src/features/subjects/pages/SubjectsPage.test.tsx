import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import { SubjectsPage } from './SubjectsPage';
import type { Subject } from '../types';

const subjectA: Subject = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Biology',
  description: 'Cell biology',
  color: '#14B8A6',
  created_at: '2026-12-24T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

const subjectB: Subject = {
  id: '22222222-2222-4222-8222-222222222222',
  name: 'Chemistry',
  description: null,
  color: null,
  created_at: '2026-12-23T10:00:00Z',
  updated_at: '2026-12-23T10:00:00Z',
};

function makeSubject(index: number): Subject {
  return {
    id: `00000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    name: `Subject ${index}`,
    description: `Description ${index}`,
    color: '#6366F1',
    created_at: '2026-12-24T10:00:00Z',
    updated_at: '2026-12-24T10:00:00Z',
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(status: number, code: string, message: string): Response {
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

function listResponse(
  items: Subject[],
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

function renderSubjectsPage() {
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
        <MemoryRouter initialEntries={['/subjects']}>
          <SubjectsPage />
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

describe('SubjectsPage listing states', () => {
  it('shows a loading skeleton and then renders real subject cards', async () => {
    const listDeferred = deferredResponse();
    const fetchMock = vi.fn(() => listDeferred.promise);
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderSubjectsPage();

    expect(
      screen.getByRole('status', { name: 'Loading subjects' }),
    ).toBeTruthy();

    listDeferred.resolve(
      listResponse([subjectA, subjectB], { total: 2 }),
    );

    expect(
      await screen.findByRole('heading', { name: 'Biology' }),
    ).toBeTruthy();
    expect(screen.getByText('Cell biology')).toBeTruthy();
    expect(screen.getByText('No description added yet.')).toBeTruthy();
    expect(screen.getByText('2 subjects')).toBeTruthy();

    const lectureLinks = screen.getAllByRole('link', {
      name: 'Open lectures',
    });
    expect(lectureLinks).toHaveLength(2);
    expect(lectureLinks[0]?.getAttribute('href')).toBe(
      `/subjects/${subjectA.id}/lectures`,
    );

    expect(
      screen.getByRole('img', { name: `Subject colour ${subjectA.color}` }),
    ).toBeTruthy();
    expect(
      screen.getAllByRole('img', { name: /Subject colour/ }),
    ).toHaveLength(1);

    const listRequests = callsFor(fetchMock, '/subjects', 'GET');
    expect(listRequests).toHaveLength(1);
    expect(listRequests[0]?.url.searchParams.get('limit')).toBe('9');
    expect(listRequests[0]?.url.searchParams.get('offset')).toBe('0');
    expect(
      new Headers(listRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
  });

  it('shows the empty state with a create action when there are no subjects', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(listResponse([], { total: 0 })));
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    expect(
      await screen.findByRole('heading', {
        name: 'Your library is ready for its first subject',
      }),
    ).toBeTruthy();
    expect(screen.getByText('0 subjects')).toBeTruthy();
    expect(
      screen.getByRole('button', { name: 'Create your first subject' }),
    ).toBeTruthy();
    expect(
      screen.queryByRole('link', { name: 'Open lectures' }),
    ).toBeNull();

    fireEvent.click(
      screen.getByRole('button', { name: 'Create your first subject' }),
    );

    const dialog = await screen.findByRole('dialog');

    expect(
      within(dialog).getByRole('heading', { name: 'Create subject' }),
    ).toBeTruthy();
  });

  it('shows a network error state and retries the list request', async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    expect(
      await screen.findByRole(
        'heading',
        { name: 'Could not load your subjects' },
        { timeout: 3000 },
      ),
    ).toBeTruthy();
    expect(
      screen.getByText(
        'Could not connect to the ClassSathi API. Check your connection and try again.',
      ),
    ).toBeTruthy();
    expect(callsFor(fetchMock, '/subjects', 'GET')).toHaveLength(2);

    fetchMock.mockImplementation(() =>
      Promise.resolve(listResponse([subjectA], { total: 1 })),
    );

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(
      await screen.findByRole('heading', { name: 'Biology' }),
    ).toBeTruthy();
    expect(callsFor(fetchMock, '/subjects', 'GET')).toHaveLength(3);
  });

  it('loads the next page with limit and offset', async () => {
    const firstPage = Array.from({ length: 9 }, (_, index) =>
      makeSubject(index + 1),
    );
    const lastSubject = makeSubject(10);

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      const offset = Number(url.searchParams.get('offset') ?? '0');

      if (offset === 9) {
        return Promise.resolve(
          listResponse([lastSubject], {
            limit: 9,
            offset: 9,
            total: 10,
          }),
        );
      }

      return Promise.resolve(
        listResponse(firstPage, { limit: 9, offset: 0, total: 10 }),
      );
    });
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    expect(
      await screen.findByRole('heading', { name: 'Subject 1' }),
    ).toBeTruthy();

    const pagination = screen.getByRole('navigation', {
      name: 'Subjects pagination',
    });
    expect(pagination.textContent).toContain('Showing 1–9 of 10 subjects');

    fireEvent.click(within(pagination).getByRole('button', { name: 'Next' }));

    expect(
      await screen.findByRole('heading', { name: 'Subject 10' }),
    ).toBeTruthy();
    expect(pagination.textContent).toContain('Showing 10–10 of 10 subjects');

    const listRequests = callsFor(fetchMock, '/subjects', 'GET');
    expect(listRequests.map((request) => request.url.searchParams.get('offset'))).toEqual([
      '0',
      '9',
    ]);
    expect(
      within(pagination).getByRole('button', { name: 'Next' }),
    ).toHaveProperty('disabled', true);
    expect(
      within(pagination).getByRole('button', { name: 'Previous' }),
    ).toHaveProperty('disabled', false);
  });
});

describe('SubjectsPage create flow', () => {
  it('validates the form before sending a create request', async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(listResponse([], { total: 0 })),
    );
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    await screen.findByRole('heading', {
      name: 'Your library is ready for its first subject',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create subject' }));

    const dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    );
    expect(within(dialog).getByText('Enter a subject name.')).toBeTruthy();

    fireEvent.change(within(dialog).getByLabelText('Subject name'), {
      target: { value: 'x'.repeat(121) },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    );
    expect(
      within(dialog).getByText('Subject name must be 120 characters or fewer.'),
    ).toBeTruthy();

    fireEvent.change(within(dialog).getByLabelText('Subject name'), {
      target: { value: 'Biology' },
    });
    fireEvent.change(within(dialog).getByLabelText(/Description/), {
      target: { value: 'x'.repeat(5001) },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    );
    expect(
      within(dialog).getByText('Description must be 5,000 characters or fewer.'),
    ).toBeTruthy();

    expect(callsFor(fetchMock, '/subjects', 'POST')).toHaveLength(0);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
  });

  it('creates a subject, closes after success and refreshes the list', async () => {
    let subjects: Subject[] = [];
    let postBody: unknown = null;
    const postDeferred = deferredResponse();
    const created: Subject = {
      ...subjectA,
      id: '33333333-3333-4333-8333-333333333333',
      name: 'Cell Biology',
      description: 'Cells and tissues',
    };

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(listResponse(subjects));
        }

        if (method === 'POST' && url.pathname.endsWith('/subjects')) {
          postBody = JSON.parse(String(init?.body));
          return postDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderSubjectsPage();

    await screen.findByRole('heading', {
      name: 'Your library is ready for its first subject',
    });
    fireEvent.click(
      screen.getByRole('button', { name: 'Create your first subject' }),
    );

    const dialog = await screen.findByRole('dialog');

    fireEvent.change(within(dialog).getByLabelText('Subject name'), {
      target: { value: 'Cell Biology' },
    });
    fireEvent.change(within(dialog).getByLabelText(/Description/), {
      target: { value: 'Cells and tissues' },
    });
    fireEvent.click(within(dialog).getByRole('radio', { name: 'Teal' }));
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    );

    await waitFor(() => {
      expect(postBody).not.toBeNull();
    });

    expect(postBody).toEqual({
      name: 'Cell Biology',
      description: 'Cells and tissues',
      color: '#14B8A6',
    });
    expect(
      within(dialog).getByRole('button', { name: 'Creating…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/Subject “Cell Biology” created\./)).toBeNull();

    subjects = [created];
    postDeferred.resolve(jsonResponse({ data: created }, 201));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(
      await screen.findByText('Subject “Cell Biology” created.'),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', { name: 'Cell Biology' }),
    ).toBeTruthy();
    expect(screen.getByText('1 subject')).toBeTruthy();

    const postRequests = callsFor(fetchMock, '/subjects', 'POST');
    expect(postRequests).toHaveLength(1);
    expect(
      new Headers(postRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
    expect(callsFor(fetchMock, '/subjects', 'GET').length).toBeGreaterThanOrEqual(
      2,
    );
  });

  it('shows a backend conflict error and keeps the dialog open', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(listResponse([]));
        }

        if (method === 'POST' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(
            errorResponse(
              409,
              'subject_name_conflict',
              'A subject with this name already exists.',
            ),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    await screen.findByRole('heading', {
      name: 'Your library is ready for its first subject',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Create subject' }));

    const dialog = await screen.findByRole('dialog');

    fireEvent.change(within(dialog).getByLabelText('Subject name'), {
      target: { value: 'Biology' },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    );

    expect(
      await within(dialog).findByText(
        'A subject with this name already exists.',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/created\./)).toBeNull();
    expect(
      within(dialog).getByRole('button', { name: 'Create subject' }),
    ).toHaveProperty('disabled', false);
    expect(callsFor(fetchMock, '/subjects', 'POST')).toHaveLength(1);
  });
});

describe('SubjectsPage edit flow', () => {
  it('populates the form, sends only changed fields and refreshes the list', async () => {
    let subjects: Subject[] = [subjectA];
    let patchBody: unknown = null;
    const patchDeferred = deferredResponse();
    const updated: Subject = { ...subjectA, name: 'Cell Biology' };

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(listResponse(subjects));
        }

        if (method === 'PATCH' && url.pathname.endsWith(`/subjects/${subjectA.id}`)) {
          patchBody = JSON.parse(String(init?.body));
          return patchDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderSubjectsPage();

    await screen.findByRole('heading', { name: 'Biology' });
    fireEvent.click(screen.getByRole('button', { name: 'Edit Biology' }));

    const dialog = await screen.findByRole('dialog');

    expect(
      within(dialog).getByRole('heading', { name: 'Edit subject' }),
    ).toBeTruthy();
    expect(
      (within(dialog).getByLabelText('Subject name') as HTMLInputElement).value,
    ).toBe('Biology');
    expect(
      (within(dialog).getByLabelText(/Description/) as HTMLTextAreaElement)
        .value,
    ).toBe('Cell biology');
    expect(
      (
        within(dialog).getByRole('radio', {
          name: 'Teal',
        }) as HTMLInputElement
      ).checked,
    ).toBe(true);

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    );
    expect(
      within(dialog).getByText('Make at least one change before saving.'),
    ).toBeTruthy();
    expect(callsFor(fetchMock, `/subjects/${subjectA.id}`, 'PATCH')).toHaveLength(
      0,
    );

    fireEvent.change(within(dialog).getByLabelText('Subject name'), {
      target: { value: 'Cell Biology' },
    });
    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Save changes' }),
    );

    await waitFor(() => {
      expect(patchBody).not.toBeNull();
    });

    expect(patchBody).toEqual({ name: 'Cell Biology' });
    expect(
      within(dialog).getByRole('button', { name: 'Saving…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();

    subjects = [updated];
    patchDeferred.resolve(jsonResponse({ data: updated }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(
      await screen.findByText('Subject “Cell Biology” updated.'),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', { name: 'Cell Biology' }),
    ).toBeTruthy();

    const patchRequests = callsFor(
      fetchMock,
      `/subjects/${subjectA.id}`,
      'PATCH',
    );
    expect(patchRequests).toHaveLength(1);
    expect(patchRequests[0]?.url.toString()).toBe(
      `${API_BASE_URL}/subjects/${subjectA.id}`,
    );
    expect(
      new Headers(patchRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
  });
});

describe('SubjectsPage delete flow', () => {
  it('requires confirmation and removes the subject after a successful delete', async () => {
    let subjects: Subject[] = [subjectA];
    const deleteDeferred = deferredResponse();

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(listResponse(subjects));
        }

        if (
          method === 'DELETE' &&
          url.pathname.endsWith(`/subjects/${subjectA.id}`)
        ) {
          return deleteDeferred.promise;
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    renderSubjectsPage();

    await screen.findByRole('heading', { name: 'Biology' });
    fireEvent.click(screen.getByRole('button', { name: 'Delete Biology' }));

    let dialog = await screen.findByRole('dialog');

    expect(
      within(dialog).getByRole('heading', { name: 'Delete “Biology”?' }),
    ).toBeTruthy();
    expect(
      within(dialog).getByText(
        /Deleting this subject also removes its lectures, transcripts, notes, quizzes, flashcards, and stored audio/,
      ),
    ).toBeTruthy();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(callsFor(fetchMock, `/subjects/${subjectA.id}`, 'DELETE')).toHaveLength(
      0,
    );
    expect(screen.getByRole('heading', { name: 'Biology' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Delete Biology' }));
    dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Delete subject' }),
    );

    await waitFor(() => {
      expect(
        callsFor(fetchMock, `/subjects/${subjectA.id}`, 'DELETE'),
      ).toHaveLength(1);
    });

    expect(
      within(dialog).getByRole('button', { name: 'Deleting…' }),
    ).toHaveProperty('disabled', true);
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/deleted\./)).toBeNull();

    subjects = [];
    deleteDeferred.resolve(new Response(null, { status: 204 }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(
      await screen.findByText('Subject “Biology” deleted.'),
    ).toBeTruthy();
    expect(
      await screen.findByRole('heading', {
        name: 'Your library is ready for its first subject',
      }),
    ).toBeTruthy();

    const deleteRequests = callsFor(
      fetchMock,
      `/subjects/${subjectA.id}`,
      'DELETE',
    );
    expect(deleteRequests).toHaveLength(1);
    expect(deleteRequests[0]?.url.toString()).toBe(
      `${API_BASE_URL}/subjects/${subjectA.id}`,
    );
    expect(
      new Headers(deleteRequests[0]?.init.headers).get('Authorization'),
    ).toBe('Bearer test-access-token');
  });

  it('shows a backend delete error and keeps the subject', async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const method = init?.method ?? 'GET';

        if (method === 'GET' && url.pathname.endsWith('/subjects')) {
          return Promise.resolve(listResponse([subjectA]));
        }

        if (method === 'DELETE') {
          return Promise.resolve(
            errorResponse(
              503,
              'storage_unavailable',
              'Subject audio cleanup is temporarily unavailable.',
            ),
          );
        }

        return Promise.reject(new Error(`Unexpected ${method} ${url}`));
      },
    );
    vi.stubGlobal('fetch', fetchMock);

    renderSubjectsPage();

    await screen.findByRole('heading', { name: 'Biology' });
    fireEvent.click(screen.getByRole('button', { name: 'Delete Biology' }));

    const dialog = await screen.findByRole('dialog');

    fireEvent.click(
      within(dialog).getByRole('button', { name: 'Delete subject' }),
    );

    expect(
      await within(dialog).findByText(
        'Subject audio cleanup is temporarily unavailable.',
      ),
    ).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(screen.queryByText(/deleted\./)).toBeNull();
    expect(
      within(dialog).getByRole('button', { name: 'Delete subject' }),
    ).toHaveProperty('disabled', false);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).toBeNull();
    });
    expect(screen.getByRole('heading', { name: 'Biology' })).toBeTruthy();
    expect(callsFor(fetchMock, `/subjects/${subjectA.id}`, 'DELETE')).toHaveLength(
      1,
    );
  });
});
