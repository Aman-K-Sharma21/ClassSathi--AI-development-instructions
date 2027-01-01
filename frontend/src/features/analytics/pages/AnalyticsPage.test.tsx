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
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';

const subjectId = '11111111-1111-4111-8111-111111111111';

const subject = {
  id: subjectId,
  name: 'Biology',
  description: null,
  color: null,
  created_at: '2026-12-20T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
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
      subjects: [
        {
          subject_id: subjectId,
          subject_name: 'Biology',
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
          learning_gaps: {
            weak: 1,
            developing: 2,
            strong: 3,
            insufficient_evidence: 0,
            total_topics: 6,
          },
        },
      ],
      activity_timeline: [
        {
          activity_date: '2026-12-28',
          quiz_attempts: 1,
          flashcard_reviews: 2,
          completed_revision_tasks: 1,
          total_events: 4,
        },
      ],
    },
  };
}

import { Routes, Route } from 'react-router-dom';
import { AnalyticsPage } from './AnalyticsPage';

function setupFetch() {
  const fetchMock = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.pathname.endsWith('/subjects')) {
      return Promise.resolve(
        jsonResponse({ data: { items: [subject], pagination: { limit: 100, offset: 0, total: 1 } } }),
      );
    }
    if (url.pathname.endsWith('/analytics/overview')) {
      return Promise.resolve(jsonResponse(analyticsBody()));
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

describe('AnalyticsPage', () => {
  it('renders metrics and charts from backend data', async () => {
    setupFetch();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/analytics']}>
          <Routes>
            <Route path="/analytics" element={<AnalyticsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('70%')).toBeTruthy();
    });
    await waitFor(
      () => {
        expect(screen.getByText('Learning-gap distribution')).toBeTruthy();
      },
      { timeout: 5000 },
    );
    expect(screen.getByText('Quiz accuracy')).toBeTruthy();
  });

  it('changes period and subject filters', async () => {
    const fetchMock = setupFetch();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/analytics']}>
          <Routes>
            <Route path="/analytics" element={<AnalyticsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('70%')).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: '7 days' }));
    fireEvent.change(screen.getByLabelText('Subject'), {
      target: { value: subjectId },
    });

    await waitFor(() => {
      const lastUrl = new URL(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0] as string);
      expect(lastUrl.searchParams.get('period_days')).toBe('7');
    });
  });

  it('shows empty activity state', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/subjects')) {
        return Promise.resolve(
          jsonResponse({ data: { items: [subject], pagination: { limit: 100, offset: 0, total: 1 } } }),
        );
      }
      if (url.pathname.endsWith('/analytics/overview')) {
        const body = analyticsBody();
        body.data.activity_timeline = [
          {
            activity_date: '2026-12-28',
            quiz_attempts: 0,
            flashcard_reviews: 0,
            completed_revision_tasks: 0,
            total_events: 0,
          },
        ];
        return Promise.resolve(jsonResponse(body));
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404));
    });
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/analytics']}>
          <Routes>
            <Route path="/analytics" element={<AnalyticsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('No study activity was recorded in this period.')).toBeTruthy();
    });
  });

  it('shows an error when analytics fails', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/subjects')) {
        return Promise.resolve(
          jsonResponse({ data: { items: [subject], pagination: { limit: 100, offset: 0, total: 1 } } }),
        );
      }
      if (url.pathname.endsWith('/analytics/overview')) {
        return Promise.resolve(jsonResponse({ detail: 'Server error' }, 500));
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404));
    });
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/analytics']}>
          <Routes>
            <Route path="/analytics" element={<AnalyticsPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText(/analytics service failed/i)).toBeTruthy();
    });
  });
});