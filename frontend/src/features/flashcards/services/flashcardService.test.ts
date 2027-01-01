import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import {
  generateFlashcards,
  listFlashcards,
} from './flashcardService';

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

describe('flashcard API requests', () => {
  it('generates flashcards with count', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          data: {
            items: [
              {
                id: '11111111-1111-4111-8111-111111111111',
                lecture_id: '22222222-2222-4222-8222-222222222222',
                front: 'Q',
                back: 'A',
                due_at: '2026-12-28T12:00:00Z',
                source_refs: [{ start_seconds: 0, end_seconds: 1 }],
              },
            ],
          },
        },
        201,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await generateFlashcards('22222222-2222-4222-8222-222222222222', 5);
    expect(result).toHaveLength(1);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ count: 5 });
  });

  it('lists flashcards with pagination', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [],
          pagination: { limit: 10, offset: 0, total: 0 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listFlashcards({ limit: 10, offset: 0 });
    expect(result.pagination.total).toBe(0);
  });
});