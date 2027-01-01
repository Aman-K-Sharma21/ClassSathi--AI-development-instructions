import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { getLearningAnalytics } from './analyticsService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const subjectId = '11111111-1111-4111-8111-111111111111';

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('analytics service requests', () => {
  it('requests overview with period and subject filters', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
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
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await getLearningAnalytics({
      periodDays: 30,
      subjectId,
    });

    expect(result.overall.quizzes.accuracy_percentage).toBe(70);
    const url = new URL(fetchMock.mock.calls[0]?.[0] as string);
    expect(url.searchParams.get('period_days')).toBe('30');
    expect(url.searchParams.get('subject_id')).toBe(subjectId);
  });
});