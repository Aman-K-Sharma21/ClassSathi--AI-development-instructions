import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { RevisionPage } from './RevisionPage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';
const planId = '33333333-3333-4333-8333-333333333333';
const taskId = '44444444-4444-4444-8444-444444444444';
const taskId2 = '55555555-5555-4555-8555-555555555555';

const subject = {
  id: subjectId,
  name: 'Biology',
  description: null,
  color: null,
  created_at: '2026-12-20T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

const lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: null,
  recorded_at: null,
  processing_status: 'ready',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-28T12:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function planSummary(overrides: Record<string, unknown> = {}) {
  return {
    id: planId,
    subject_id: subjectId,
    title: 'Biology revision plan',
    start_date: '2026-12-28',
    end_date: '2027-01-03',
    target_date: null,
    status: 'active',
    total_tasks: 2,
    pending_tasks: 1,
    completed_tasks: 1,
    created_at: '2026-12-28T10:00:00Z',
    updated_at: '2026-12-28T10:00:00Z',
    ...overrides,
  };
}

function task(overrides: Record<string, unknown> = {}) {
  return {
    id: taskId,
    title: 'Review weak topic: Cell structure',
    task_type: 'review_weak_topic',
    priority: 'high',
    description: 'Revise this lecture because its stored topic mastery is weak.',
    scheduled_for: '2026-12-28',
    status: 'pending',
    position: 0,
    completed_at: null,
    lecture_id: lectureId,
    lecture_title: 'Cell structure',
    topic_key: `lecture:${lectureId.replace(/-/g, '')}`,
    ...overrides,
  };
}

function planDetail(overrides: Record<string, unknown> = {}) {
  return {
    ...planSummary(),
    tasks: [
      task(),
      task({
        id: taskId2,
        title: 'Review flashcards',
        task_type: 'review_flashcards_upcoming',
        priority: 'normal',
        description: 'Review flashcards due within the planning horizon.',
        status: 'completed',
        completed_at: '2026-12-28T11:00:00Z',
      }),
    ],
    ...overrides,
  };
}

function renderPage(initialEntry = '/revision') {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/revision" element={<RevisionPage />} />
          <Route
            path="/subjects/:subjectId/lectures"
            element={<div>Subject lectures route</div>}
          />
          <Route
            path="/lectures/:lectureId"
            element={<div>Lecture workspace route</div>}
          />
          <Route
            path="/learning-gaps"
            element={<div>Learning gaps route</div>}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

let fetchMock: ReturnType<typeof vi.fn>;

function setupFetch(options?: {
  planTotal?: number;
  plans?: unknown[];
  detail?: unknown;
  detailStatus?: number;
  generateStatus?: number;
  taskStatus?: number;
  listStatus?: number;
}) {
  const plans = options?.plans ?? [planSummary()];
  const planTotal = options?.planTotal ?? plans.length;
  const detail = options?.detail ?? planDetail();
  const detailStatus = options?.detailStatus ?? 200;
  const generateStatus = options?.generateStatus ?? 200;
  const taskStatus = options?.taskStatus ?? 200;
  const listStatus = options?.listStatus ?? 200;

  fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = init?.method ?? 'GET';

    if (method === 'GET' && url.pathname.endsWith('/subjects')) {
      return Promise.resolve(
        jsonResponse({ data: { items: [subject], pagination: { limit: 100, offset: 0, total: 1 } } }),
      );
    }

    if (method === 'GET' && url.pathname.endsWith(`/subjects/${subjectId}/lectures`)) {
      return Promise.resolve(
        jsonResponse({ data: { items: [lecture], pagination: { limit: 100, offset: 0, total: 1 } } }),
      );
    }

    if (method === 'GET' && url.pathname.endsWith('/revision/plans')) {
      if (listStatus !== 200) {
        return Promise.resolve(jsonResponse({ detail: 'Server error' }, listStatus));
      }
      return Promise.resolve(
        jsonResponse({
          data: {
            items: plans,
            pagination: { limit: 20, offset: Number(url.searchParams.get('offset') ?? 0), total: planTotal },
          },
        }),
      );
    }

    if (method === 'GET' && url.pathname.includes('/revision/plans/')) {
      if (detailStatus !== 200) {
        return Promise.resolve(jsonResponse({ detail: 'Not found' }, detailStatus));
      }
      return Promise.resolve(jsonResponse({ data: detail }));
    }

    if (method === 'POST' && url.pathname.endsWith('/revision/plans/generate')) {
      if (generateStatus !== 200) {
        return Promise.resolve(jsonResponse({ detail: 'Validation failed' }, generateStatus));
      }
      return Promise.resolve(
        jsonResponse({
          data: {
            ...planSummary({ id: '99999999-9999-4999-8999-999999999999' }),
            tasks: [task()],
            created_tasks: 1,
          },
        }),
      );
    }

    if (method === 'PATCH' && url.pathname.includes('/revision/tasks/')) {
      if (taskStatus !== 200) {
        return Promise.resolve(jsonResponse({ detail: 'Conflict' }, taskStatus));
      }
      const body = JSON.parse(String(init?.body ?? '{}'));
      const nextStatus = body.status;
      return Promise.resolve(
        jsonResponse({
          data: task({
            id: url.pathname.split('/').pop(),
            status: nextStatus,
            completed_at:
              nextStatus === 'completed' ? '2026-12-28T11:00:00Z' : null,
          }),
        }),
      );
    }

    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404));
  });

  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('RevisionPage', () => {
  it('renders plan list with progress', async () => {
    setupFetch();
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Biology revision plan')).toBeTruthy();
    });
    expect(screen.getByText('1/2 completed')).toBeTruthy();
  });

  it('filters by subject and status through URL', async () => {
    setupFetch();
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Biology revision plan')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText('Subject'), {
      target: { value: subjectId },
    });
    await waitFor(() => {
      const url = new URL(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string);
      expect(url.searchParams.get('subject_id')).toBe(subjectId);
    });

    fireEvent.change(screen.getByLabelText('Status'), {
      target: { value: 'active' },
    });
    await waitFor(() => {
      const url = new URL(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string);
      expect(url.searchParams.get('status')).toBe('active');
    });
  });

  it('paginates plans', async () => {
    setupFetch({ planTotal: 25 });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Biology revision plan')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Next/i }));
    await waitFor(() => {
      const url = new URL(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string);
      expect(url.searchParams.get('offset')).toBe('20');
    });
  });

  it('opens plan detail and shows task statuses', async () => {
    setupFetch();
    renderPage(`/revision?planId=${planId}`);

    await waitFor(() => {
      expect(screen.getByText('Review weak topic: Cell structure')).toBeTruthy();
    });
    expect(screen.getAllByText('Pending').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Completed').length).toBeGreaterThan(0);
  });

  it('updates task status after confirmation', async () => {
    setupFetch();
    renderPage(`/revision?planId=${planId}`);

    await waitFor(() => {
      expect(screen.getByText('Review weak topic: Cell structure')).toBeTruthy();
    });

    const completedButtons = screen.getAllByRole('button', { name: 'Completed' });
    fireEvent.click(completedButtons[0]);

    await waitFor(() => {
      expect(fetchMock.mock.calls.some((call) => {
        const url = new URL(call[0] as string);
        return (call[1] as RequestInit)?.method === 'PATCH' && url.pathname.includes(taskId);
      })).toBe(true);
    });
  });

  it('preserves task status when update fails', async () => {
    setupFetch({ taskStatus: 409 });
    renderPage(`/revision?planId=${planId}`);

    await waitFor(() => {
      expect(screen.getByText('Review weak topic: Cell structure')).toBeTruthy();
    });

    const completedButtons = screen.getAllByRole('button', { name: 'Completed' });
    fireEvent.click(completedButtons[0]);

    await waitFor(() => {
      expect(screen.getByText(/updated elsewhere/i)).toBeTruthy();
    });
    expect(screen.getAllByText('Pending').length).toBeGreaterThan(0);
  });

  it('calculates progress from actual task counts', async () => {
    setupFetch();
    renderPage(`/revision?planId=${planId}`);

    await waitFor(() => {
      expect(screen.getByText('1/2 completed')).toBeTruthy();
    });
  });

  it('shows empty state for a plan without tasks', async () => {
    setupFetch({ detail: planDetail({ tasks: [] }) });
    renderPage(`/revision?planId=${planId}`);

    await waitFor(() => {
      expect(screen.getByText('This plan has no tasks.')).toBeTruthy();
    });
  });

  it('generates a plan and opens it', async () => {
    setupFetch();
    renderPage();

    fireEvent.click(screen.getByRole('button', { name: /Generate plan/i }));
    await waitFor(() => {
      expect(screen.getByText('Generate revision plan')).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText('Subject (optional)'), {
      target: { value: subjectId },
    });
    fireEvent.change(screen.getByLabelText('Lecture (optional)'), {
      target: { value: lectureId },
    });
    fireEvent.change(screen.getByLabelText('Horizon (days)'), {
      target: { value: '14' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'Generate plan' }));

    await waitFor(() => {
      expect(fetchMock.mock.calls.some((call) => {
        const url = new URL(call[0] as string);
        return url.pathname.endsWith('/revision/plans/generate') && (call[1] as RequestInit)?.method === 'POST';
      })).toBe(true);
    });
    await waitFor(() => {
      expect(screen.getByText('Review weak topic: Cell structure')).toBeTruthy();
    });
  });

  it('shows an error when plan list fails', async () => {
    setupFetch({ listStatus: 500 });
    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/revision service failed/i)).toBeTruthy();
    });
  });
});