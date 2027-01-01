import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_BASE_URL, setAccessToken } from '@/services/apiClient';
import {
  generateQuiz,
  getQuizAttempt,
  listQuizAttempts,
  listQuizzes,
  parseQuiz,
  parseQuizAttempt,
  parseQuizListData,
  startQuizAttempt,
  submitQuizAttempt,
} from './quizService';
import type { Quiz } from '../types';

const lectureId = '44444444-4444-4444-8444-444444444444';
const quizId = '77777777-7777-4777-8777-777777777777';
const attemptId = '88888888-8888-4888-8888-888888888888';

const quiz: Quiz = {
  id: quizId,
  title: 'Cell quiz',
  questions: [
    {
      id: '99999999-9999-4999-8999-999999999999',
      position: 0,
      question_type: 'multiple_choice',
      prompt: 'What is a cell?',
      options: ['Unit of life', 'Organ'],
    },
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('quiz API requests', () => {
  it('lists quizzes with filters and pagination', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              id: quizId,
              lecture_id: lectureId,
              title: 'Cell quiz',
              question_count: 1,
              created_at: '2026-12-28T12:00:00Z',
            },
          ],
          pagination: { limit: 10, offset: 0, total: 1 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listQuizzes({
      lecture_id: lectureId,
      limit: 10,
      offset: 0,
    });

    expect(result.items).toHaveLength(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const parsed = new URL(url);
    expect(parsed.pathname).toBe('/api/v1/quizzes');
    expect(parsed.searchParams.get('lecture_id')).toBe(lectureId);
    expect(parsed.searchParams.get('limit')).toBe('10');
    expect(parsed.searchParams.get('offset')).toBe('0');
    expect(init.method).toBe('GET');
    expect(new Headers(init.headers).get('Authorization')).toBe(
      'Bearer test-access-token',
    );
  });

  it('generates a quiz from a lecture', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: quiz }, 201),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await generateQuiz(lectureId, {
      title: 'Cell quiz',
      question_count: 5,
      difficulty: 'mixed',
      question_types: ['multiple_choice'],
    });

    expect(result).toEqual(quiz);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE_URL}/lectures/${lectureId}/quizzes`);
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({
      title: 'Cell quiz',
      question_count: 5,
      difficulty: 'mixed',
      question_types: ['multiple_choice'],
    });
  });

  it('starts, gets, and submits an attempt', async () => {
    const startResponse = {
      id: attemptId,
      quiz_id: quizId,
      status: 'in_progress',
      started_at: '2026-12-28T12:00:00Z',
      question_count: 1,
    };
    const attemptResponse = {
      id: attemptId,
      quiz_id: quizId,
      status: 'submitted',
      score: 1,
      correct_count: 1,
      question_count: 1,
      started_at: '2026-12-28T12:00:00Z',
      submitted_at: '2026-12-28T12:01:00Z',
      answers: [
        {
          question_id: quiz.questions[0].id,
          answer: 'Unit of life',
          is_correct: true,
          points_awarded: 1,
          explanation: 'A cell is the basic unit of life.',
        },
      ],
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ data: startResponse }, 201))
      .mockResolvedValueOnce(jsonResponse({ data: attemptResponse }))
      .mockResolvedValueOnce(jsonResponse({ data: attemptResponse }));
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const started = await startQuizAttempt(quizId);
    expect(started.id).toBe(attemptId);

    const fetched = await getQuizAttempt(attemptId);
    expect(fetched.status).toBe('submitted');

    const submitted = await submitQuizAttempt(attemptId, {
      answers: [
        {
          question_id: quiz.questions[0].id,
          answer: 'Unit of life',
        },
      ],
    });
    expect(submitted.correct_count).toBe(1);

    const submitCall = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(submitCall[0]).toBe(
      `${API_BASE_URL}/quiz-attempts/${attemptId}/submit`,
    );
    expect(JSON.parse(String(submitCall[1].body))).toEqual({
      answers: [
        {
          question_id: quiz.questions[0].id,
          answer: 'Unit of life',
        },
      ],
    });
  });

  it('lists quiz attempts', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              id: attemptId,
              quiz_id: quizId,
              status: 'submitted',
              score: 1,
              correct_count: 1,
              question_count: 1,
              started_at: '2026-12-28T12:00:00Z',
              submitted_at: '2026-12-28T12:01:00Z',
            },
          ],
          pagination: { limit: 10, offset: 0, total: 1 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listQuizAttempts(quizId, { limit: 10, offset: 0 });
    expect(result.items).toHaveLength(1);
    expect(result.items[0].status).toBe('submitted');
  });

  it('parses quiz and attempt data', () => {
    expect(parseQuiz({ id: quizId, title: 'Cell quiz', questions: quiz.questions })).toEqual(
      quiz,
    );
    expect(
      parseQuizListData({
        items: [
          {
            id: quizId,
            lecture_id: lectureId,
            title: 'Cell quiz',
            question_count: 1,
            created_at: '2026-12-28T12:00:00Z',
          },
        ],
        pagination: { limit: 10, offset: 0, total: 1 },
      }).items,
    ).toHaveLength(1);
    expect(
      parseQuizAttempt({
        id: attemptId,
        quiz_id: quizId,
        status: 'submitted',
        score: 1,
        correct_count: 1,
        question_count: 1,
        started_at: '2026-12-28T12:00:00Z',
        submitted_at: '2026-12-28T12:01:00Z',
        answers: [],
      }).id,
    ).toBe(attemptId);
  });
});