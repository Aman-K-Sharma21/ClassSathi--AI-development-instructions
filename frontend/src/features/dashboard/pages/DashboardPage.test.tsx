import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import {
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { AuthProvider } from '@/features/auth/AuthContext';
import { DashboardPage } from './DashboardPage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';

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

function analyticsBody() {
  return {
    data: {
      period: {
        period_days: 30,
        start_date: '2026-11-28',
        end_date: '2026-12-28',
        start_at: '2026-11-28T00:00:00Z',
        end_at: '2026-12-28T23:59:59Z',
        timezone: 'UTC',
        timezone_fallback: false,
      },
      overall: {
        quizzes: {
          submitted_attempts: 2,
          graded_questions: 10,
          correct_answers: 7,
          accuracy_percentage: 70,
          average_quiz_percentage: 75,
        },
        flashcards: {
          total_reviews: 5,
          rating_counts: { again: 1, hard: 1, good: 2, easy: 1 },
          distinct_reviewed_flashcards: 4,
          due_flashcards: 3,
          overdue_flashcards: 1,
        },
        revision: {
          total_tasks: 4,
          completed_tasks: 2,
          pending_tasks: 1,
          skipped_tasks: 1,
          completion_percentage: 50,
        },
      },
      learning_gaps: {
        weak: 1,
        developing: 2,
        strong: 3,
        insufficient_evidence: 0,
        total_topics: 6,
      },
      subjects: [],
      activity_timeline: [],
    },
  };
}

function setupFetch(options?: { subjects?: unknown[]; analyticsStatus?: number }) {
  const subjects = options?.subjects ?? [subject];
  const analyticsStatus = options?.analyticsStatus ?? 200;
  document.cookie = 'classsathi_csrf=test-csrf; path=/';

  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = init?.method ?? 'GET';
    if (method === 'POST' && url.pathname.endsWith('/auth/refresh')) {
      return Promise.resolve(
        jsonResponse({
          data: {
            access_token: 'test-access-token',
            token_type: 'bearer',
            expires_in: 3600,
            csrf_token: 'test-csrf',
          },
        }),
      );
    }
    if (url.pathname.endsWith('/auth/me')) {
      return Promise.resolve(
        jsonResponse({ data: { id: 'user-1', display_name: 'Ada Lovelace', email: 'ada@example.com' } }),
      );
    }
    if (url.pathname.endsWith('/subjects')) {
      return Promise.resolve(
        jsonResponse({ data: { items: subjects, pagination: { limit: 100, offset: 0, total: subjects.length } } }),
      );
    }
    if (url.pathname.endsWith(`/subjects/${subjectId}/lectures`)) {
      return Promise.resolve(
        jsonResponse({ data: { items: [lecture], pagination: { limit: 20, offset: 0, total: 1 } } }),
      );
    }
    if (url.pathname.endsWith('/analytics/overview')) {
      if (analyticsStatus !== 200) {
        return Promise.resolve(jsonResponse({ detail: 'Server error' }, analyticsStatus));
      }
      return Promise.resolve(jsonResponse(analyticsBody()));
    }
    if (url.pathname.endsWith('/revision/plans')) {
      return Promise.resolve(
        jsonResponse({ data: { items: [], pagination: { limit: 5, offset: 0, total: 0 } } }),
      );
    }
    return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404));
  });

  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');
  return fetchMock;
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('DashboardPage', () => {
  it('renders welcome with display name', async () => {
    setupFetch();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/dashboard']}>
            <Routes>
              <Route path="/dashboard" element={<DashboardPage />} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Welcome, Ada Lovelace')).toBeTruthy();
    });
  });

  it('renders subject and lecture cards', async () => {
    setupFetch();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/dashboard']}>
            <Routes>
              <Route path="/dashboard" element={<DashboardPage />} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Biology')).toBeTruthy();
      expect(screen.getByText('Cell structure')).toBeTruthy();
    });
  });

  it('shows empty dashboard for new student', async () => {
    setupFetch({ subjects: [] });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/dashboard']}>
            <Routes>
              <Route path="/dashboard" element={<DashboardPage />} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Create a subject')).toBeTruthy();
    });
  });

  it('shows partial analytics error without hiding subjects', async () => {
    setupFetch({ analyticsStatus: 500 });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/dashboard']}>
            <Routes>
              <Route path="/dashboard" element={<DashboardPage />} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Biology')).toBeTruthy();
      expect(screen.getByText(/Could not load learning overview/i)).toBeTruthy();
    });
  });
});