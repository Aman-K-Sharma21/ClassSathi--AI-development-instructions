import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { QuizAttemptPage } from './QuizAttemptPage';

const quizId = '77777777-7777-4777-8777-777777777777';
const attemptId = '88888888-8888-4888-8888-888888888888';
const question1 = '99999999-9999-4999-8999-999999999991';
const question2 = '99999999-9999-4999-8999-999999999992';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[`/quizzes/${quizId}/attempts/${attemptId}`]}>
        <Routes>
          <Route
            path="/quizzes/:quizId/attempts/:attemptId"
            element={<QuizAttemptPage />}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('QuizAttemptPage', () => {
  beforeEach(() => {
    sessionStorage.clear();
    setAccessToken('test-access-token');
  });

  afterEach(() => {
    sessionStorage.clear();
    setAccessToken(null);
    vi.unstubAllGlobals();
  });

  it('prevents submission when answers are incomplete and moves to the first unanswered question', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith(`/quizzes/${quizId}`)) {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: quizId,
              title: 'Cell quiz',
              questions: [
                {
                  id: question1,
                  position: 0,
                  question_type: 'multiple_choice',
                  prompt: 'Question one',
                  options: ['A', 'B'],
                },
                {
                  id: question2,
                  position: 1,
                  question_type: 'multiple_choice',
                  prompt: 'Question two',
                  options: ['C', 'D'],
                },
              ],
            },
          }),
        );
      }

      if (url.pathname.endsWith(`/quiz-attempts/${attemptId}`)) {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: attemptId,
              quiz_id: quizId,
              status: 'in_progress',
              score: null,
              correct_count: null,
              question_count: 2,
              started_at: '2026-12-28T12:00:00Z',
              submitted_at: null,
              answers: [],
            },
          }),
        );
      }

      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(await screen.findByText('Question one')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Submit quiz' }));

    expect(
      await screen.findByText(/2 question\(s\) are unanswered/),
    ).toBeTruthy();
    expect(screen.getByText('Question one')).toBeTruthy();
    expect(
      fetchMock.mock.calls.some((call) =>
        String(call[0]).includes('/submit'),
      ),
    ).toBe(false);

    fireEvent.click(screen.getByLabelText('A'));
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByText('Question two')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Submit quiz' }));
    expect(
      await screen.findByText(/1 question\(s\) are unanswered/),
    ).toBeTruthy();
    expect(screen.getByText('Question two')).toBeTruthy();
  });

  it('preserves selected answers in sessionStorage across a remount', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith(`/quizzes/${quizId}`)) {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: quizId,
              title: 'Cell quiz',
              questions: [
                {
                  id: question1,
                  position: 0,
                  question_type: 'multiple_choice',
                  prompt: 'Question one',
                  options: ['A', 'B'],
                },
              ],
            },
          }),
        );
      }

      if (url.pathname.endsWith(`/quiz-attempts/${attemptId}`)) {
        return Promise.resolve(
          jsonResponse({
            data: {
              id: attemptId,
              quiz_id: quizId,
              status: 'in_progress',
              score: null,
              correct_count: null,
              question_count: 1,
              started_at: '2026-12-28T12:00:00Z',
              submitted_at: null,
              answers: [],
            },
          }),
        );
      }

      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const { unmount } = renderPage();
    expect(await screen.findByText('Question one')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('A'));
    await waitFor(() => {
      expect(
        JSON.parse(sessionStorage.getItem(`classsathi:quiz-attempt:${attemptId}:answers`) ?? '{}'),
      ).toEqual({ [question1]: 'A' });
    });
    unmount();

    renderPage();
    expect(await screen.findByText('Question one')).toBeTruthy();
    expect((screen.getByLabelText('A') as HTMLInputElement).checked).toBe(true);
  });
});