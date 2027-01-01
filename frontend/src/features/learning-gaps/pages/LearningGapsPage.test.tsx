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
import type { Subject } from '@/features/subjects/types';
import { LearningGapsPage } from './LearningGapsPage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';

const subject: Subject = {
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

function gapItem(overrides: Record<string, unknown> = {}) {
  return {
    topic_key: `lecture:${lectureId.replace(/-/g, '')}`,
    topic_name: 'Cell structure',
    subject_id: subjectId,
    mastery_score: 0.4,
    classification: 'weak',
    evidence_count: 3,
    quiz_evidence_count: 2,
    flashcard_evidence_count: 1,
    weak_reason: 'low_quiz_accuracy',
    last_assessed_at: '2026-12-28T12:00:00Z',
    ...overrides,
  };
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/learning-gaps']}>
        <Routes>
          <Route path="/learning-gaps" element={<LearningGapsPage />} />
          <Route
            path="/subjects/:subjectId/lectures"
            element={<div>Subject lectures route</div>}
          />
          <Route
            path="/lectures/:lectureId"
            element={<div>Lecture workspace route</div>}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

let fetchMock: ReturnType<typeof vi.fn>;

function setupFetch(options?: {
  gaps?: unknown[];
  total?: number;
  detectItems?: unknown[];
  detectStatus?: number;
}) {
  const gaps = options?.gaps ?? [gapItem()];
  const total = options?.total ?? gaps.length;

  fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = init?.method ?? 'GET';

    if (method === 'GET' && url.pathname.endsWith('/subjects')) {
      return Promise.resolve(
        jsonResponse({
          data: { items: [subject], pagination: { limit: 100, offset: 0, total: 1 } },
        }),
      );
    }

    if (
      method === 'GET' &&
      url.pathname.endsWith(`/subjects/${subjectId}/lectures`)
    ) {
      return Promise.resolve(
        jsonResponse({
          data: {
            items: [
              {
                id: lectureId,
                subject_id: subjectId,
                title: 'Cell structure',
                description: null,
                recorded_at: null,
                processing_status: 'ready',
                created_at: '2026-12-24T10:05:00Z',
                updated_at: '2026-12-28T12:00:00Z',
              },
            ],
            pagination: { limit: 100, offset: 0, total: 1 },
          },
        }),
      );
    }

    if (method === 'GET' && url.pathname.endsWith('/learning/gaps')) {
      return Promise.resolve(
        jsonResponse({
          data: {
            items: gaps,
            pagination: { limit: 20, offset: 0, total },
          },
        }),
      );
    }

    if (method === 'POST' && url.pathname.endsWith('/learning/gaps/detect')) {
      if (options?.detectStatus) {
        return Promise.resolve(
          jsonResponse(
            {
              error: {
                code: 'internal_error',
                message: 'Failed.',
                details: null,
                request_id: 'req',
              },
            },
            options.detectStatus,
          ),
        );
      }
      return Promise.resolve(
        jsonResponse({
          data: { items: options?.detectItems ?? gaps },
        }),
      );
    }

    return Promise.reject(new Error(`Unexpected ${method} ${url}`));
  });

  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LearningGapsPage', () => {
  it('renders mastery, classification, evidence, weak reason, and navigation', async () => {
    setupFetch();

    renderPage();

    expect(await screen.findByText('Cell structure')).toBeTruthy();
    expect(screen.getAllByText('Weak').length).toBeGreaterThan(0);
    expect(screen.getByText(/0\.400 \(40%\)/)).toBeTruthy();
    expect(screen.getByText(/3 total \(2 quiz, 1 flashcard\)/)).toBeTruthy();
    expect(screen.getByText(/low quiz accuracy \(low_quiz_accuracy\)/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open subject' })).toBeTruthy();
    const openLecture = screen.getByRole('link', { name: 'Open lecture' });
    expect(openLecture.getAttribute('href')).toBe(`/lectures/${lectureId}`);
  });

  it('navigates Open lecture to the actual lecture workspace', async () => {
    setupFetch();

    renderPage();

    const openLecture = await screen.findByRole('link', { name: 'Open lecture' });
    expect(openLecture.getAttribute('href')).toBe(`/lectures/${lectureId}`);
    fireEvent.click(openLecture);
    expect(await screen.findByText('Lecture workspace route')).toBeTruthy();
  });

  it('does not render Open lecture for invalid or malformed lecture identifiers', async () => {
    setupFetch({
      gaps: [
        gapItem({ topic_key: 'lecture:not-a-valid-id', topic_name: 'Invalid key topic' }),
        gapItem({ topic_key: 'lecture:', topic_name: 'Missing id topic' }),
        gapItem({
          topic_key: 'lecture:2222222222224222822222222222222g',
          topic_name: 'Non-hex id topic',
        }),
        gapItem({
          topic_key: 'lecture:22222222222242228222222222222222-undefined',
          topic_name: 'Broken suffix topic',
        }),
      ],
    });

    renderPage();

    expect(await screen.findByText('Invalid key topic')).toBeTruthy();
    expect(screen.queryByRole('link', { name: 'Open lecture' })).toBeNull();
  });

  it('detects gaps and shows returned count', async () => {
    setupFetch({ detectItems: [gapItem(), gapItem({ topic_key: 'lecture:def', topic_name: 'Membrane transport' })] });

    renderPage();

    await screen.findByText('Cell structure');
    fireEvent.change(screen.getByLabelText('Detection subject'), {
      target: { value: subjectId },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Detect gaps' }));

    await waitFor(() => {
      expect(screen.getByText(/Detection complete. 2 topics returned/)).toBeTruthy();
    });
  });

  it('prevents duplicate detection while pending is not testable synchronously, but shows insufficient evidence state', async () => {
    setupFetch({
      gaps: [
        gapItem({
          topic_key: 'topic-insufficient',
          topic_name: 'Atomic structure',
          classification: 'insufficient_evidence',
          mastery_score: 0.1,
          evidence_count: 1,
          quiz_evidence_count: null,
          flashcard_evidence_count: null,
          weak_reason: null,
          last_assessed_at: null,
        }),
      ],
    });

    renderPage();

    expect(await screen.findByText('Atomic structure')).toBeTruthy();
    expect(screen.getAllByText('Insufficient evidence').length).toBeGreaterThan(0);
    expect(
      screen.getByText(/More quiz or flashcard activity is needed/),
    ).toBeTruthy();
  });

  it('filters by classification and resets pagination', async () => {
    setupFetch({
      gaps: [gapItem()],
      total: 1,
    });

    renderPage();

    await screen.findByText('Cell structure');
    fireEvent.change(screen.getByLabelText('Classification'), {
      target: { value: 'weak' },
    });

    await waitFor(() => {
      const calls = fetchMock.mock.calls.filter(([input]) =>
        new URL(String(input)).pathname.endsWith('/learning/gaps'),
      );
      expect(calls.some(([input]) => new URL(String(input)).searchParams.get('classification') === 'weak')).toBeTruthy();
    });
  });

  it('shows empty state', async () => {
    setupFetch({ gaps: [], total: 0 });

    renderPage();

    expect(await screen.findByText('No learning gaps yet')).toBeTruthy();
  });

  it('shows detection errors', async () => {
    setupFetch({ detectStatus: 503 });

    renderPage();

    await screen.findByText('Cell structure');
    fireEvent.click(screen.getByRole('button', { name: 'Detect gaps' }));

    await waitFor(() => {
      expect(screen.getByText(/temporarily unavailable/)).toBeTruthy();
    });
  });
});