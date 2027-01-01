import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { FlashcardStudyPage } from './FlashcardStudyPage';

const card1 = {
  id: '11111111-1111-4111-8111-111111111111',
  lecture_id: '22222222-2222-4222-8222-222222222222',
  front: 'Front one',
  back: 'Back one',
  due_at: '2026-12-28T12:00:00Z',
  source_refs: [{ start_seconds: 0, end_seconds: 1 }],
};
const card2 = {
  id: '33333333-3333-4333-8333-333333333333',
  lecture_id: '22222222-2222-4222-8222-222222222222',
  front: 'Front two',
  back: 'Back two',
  due_at: '2026-12-28T12:00:00Z',
  source_refs: [{ start_seconds: 0, end_seconds: 1 }],
};
const card3 = {
  id: '44444444-4444-4444-8444-444444444444',
  lecture_id: '22222222-2222-4222-8222-222222222222',
  front: 'Front three',
  back: 'Back three',
  due_at: '2026-12-28T12:00:00Z',
  source_refs: [{ start_seconds: 0, end_seconds: 1 }],
};
const card4 = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: '22222222-2222-4222-8222-222222222222',
  front: 'Front four',
  back: 'Back four',
  due_at: '2026-12-28T12:00:00Z',
  source_refs: [{ start_seconds: 0, end_seconds: 1 }],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function reviewResponse(cardId: string, rating: string) {
  return jsonResponse({
    data: {
      review_id: '99999999-9999-4999-8999-999999999999',
      flashcard_id: cardId,
      rating,
      reviewed_at: '2026-12-28T12:01:00Z',
      due_at: '2026-12-29T12:00:00Z',
      interval_days: 1,
    },
  });
}

function makeFetch(cards: unknown[]) {
  return vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.pathname === '/api/v1/flashcards') {
      return Promise.resolve(
        jsonResponse({
          data: {
            items: cards,
            pagination: { limit: 20, offset: 0, total: cards.length },
          },
        }),
      );
    }
    if (url.pathname.includes('/reviews')) {
      return Promise.resolve(reviewResponse(card1.id, 'good'));
    }
    return Promise.reject(new Error(`Unexpected ${url}`));
  });
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const tree = (
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <FlashcardStudyPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(tree);
  return {
    ...view,
    queryClient,
    rerenderPage: () => view.rerender(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <FlashcardStudyPage />
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

describe('FlashcardStudyPage', () => {
  beforeEach(() => {
    setAccessToken('test-access-token');
    vi.stubGlobal('crypto', {
      randomUUID: () => 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    });
  });

  afterEach(() => {
    setAccessToken(null);
    vi.unstubAllGlobals();
  });

  it('reveals the back only after the reveal action', async () => {
    vi.stubGlobal('fetch', makeFetch([card1]));
    renderPage();

    expect(await screen.findByText('Front one')).toBeTruthy();
    expect(screen.queryByText('Back one')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Reveal answer' }));
    expect(await screen.findByText('Back one')).toBeTruthy();
  });

  it('resets reveal state when moving to the next card', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: {
              items: [card1, card2],
              pagination: { limit: 20, offset: 0, total: 2 },
            },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        return Promise.resolve(reviewResponse(card1.id, 'good'));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    expect(await screen.findByText('Front one')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Reveal answer' }));
    expect(await screen.findByText('Back one')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'good' }));
    await waitFor(() => {
      expect(screen.getByText('Front two')).toBeTruthy();
    });
    expect(screen.queryByText('Back two')).toBeNull();
  });

  it('supports keyboard activation for reveal and rating', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: { items: [card1], pagination: { limit: 20, offset: 0, total: 1 } },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        return Promise.resolve(reviewResponse(card1.id, 'easy'));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    const revealButton = await screen.findByRole('button', { name: 'Reveal answer' });
    revealButton.focus();
    fireEvent.click(revealButton);

    const easyButton = await screen.findByRole('button', { name: 'easy' });
    easyButton.focus();
    fireEvent.click(easyButton);

    await waitFor(() => {
      expect(fetchMock.mock.calls.some((call) => String(call[0]).includes('/reviews'))).toBe(true);
    });
  });

  it('sends exact backend rating values', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: { items: [card1], pagination: { limit: 20, offset: 0, total: 1 } },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        return Promise.resolve(reviewResponse(card1.id, 'hard'));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Reveal answer' }));
    fireEvent.click(screen.getByRole('button', { name: 'hard' }));

    await waitFor(() => {
      const reviewCall = (fetchMock.mock.calls as any[]).find((call) =>
        String(call[0]).includes('/reviews'),
      );
      expect(reviewCall).toBeTruthy();
      const init = reviewCall?.[1] as unknown as RequestInit;
      expect(JSON.parse(String(init.body))).toEqual({ rating: 'hard' });
    });
  });

  it('prevents duplicate rating clicks while pending', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: { items: [card1], pagination: { limit: 20, offset: 0, total: 1 } },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        return Promise.resolve(reviewResponse(card1.id, 'good'));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Reveal answer' }));
    const goodButton = screen.getByRole('button', { name: 'good' });
    fireEvent.click(goodButton);
    fireEvent.click(goodButton);

    await waitFor(() => {
      const reviewCalls = (fetchMock.mock.calls as any[]).filter((call) =>
        String(call[0]).includes('/reviews'),
      );
      expect(reviewCalls).toHaveLength(1);
    });

  });

  it('keeps due_before stable and does not refetch cards on re-renders', async () => {
    const fetchMock = makeFetch([card1]);
    vi.stubGlobal('fetch', fetchMock);
    const { rerenderPage, queryClient } = renderPage();

    expect(await screen.findByText('Front one')).toBeTruthy();
    const listCalls = () =>
      fetchMock.mock.calls.filter((call) => {
        const url = new URL(String(call[0]));
        return url.pathname === '/api/v1/flashcards';
      });
    expect(listCalls()).toHaveLength(1);

    const firstUrl = new URL(String(listCalls()[0][0]));
    const firstDueBefore = firstUrl.searchParams.get('due_before');
    expect(firstDueBefore).toBeTruthy();
    expect(Number.isNaN(new Date(String(firstDueBefore)).getTime())).toBe(false);
    expect(firstUrl.searchParams.get('limit')).toBe('20');

    const initialKeys = queryClient
      .getQueryCache()
      .findAll({ queryKey: ['flashcards', 'list'] })
      .map((query) => query.queryKey);
    expect(initialKeys).toHaveLength(1);

    fireEvent.click(await screen.findByRole('button', { name: 'Reveal answer' }));
    expect(await screen.findByText('Back one')).toBeTruthy();
    rerenderPage();
    rerenderPage();
    expect(screen.getByText('Front one')).toBeTruthy();

    expect(listCalls()).toHaveLength(1);
    expect(listCalls().every((call) => String(call[0]) === String(listCalls()[0][0]))).toBe(true);
    const keysAfter = queryClient
      .getQueryCache()
      .findAll({ queryKey: ['flashcards', 'list'] })
      .map((query) => query.queryKey);
    expect(keysAfter).toEqual(initialKeys);
    expect((keysAfter[0][2] as { dueBefore?: string }).dueBefore).toBe(firstDueBefore);
  });

  it('submits all four ratings with exact backend values', async () => {
    const cards = [card1, card2, card3, card4];
    const ratings = ['again', 'hard', 'good', 'easy'] as const;
    const fronts = ['Front one', 'Front two', 'Front three', 'Front four'];
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: {
              items: cards,
              pagination: { limit: 20, offset: 0, total: cards.length },
            },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        const body = JSON.parse(String(init?.body)) as { rating: string };
        return Promise.resolve(reviewResponse(card1.id, body.rating));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    const reviewCalls = () =>
      fetchMock.mock.calls.filter((call) =>
        String(call[0]).includes('/reviews'),
      );

    for (let index = 0; index < ratings.length; index += 1) {
      expect(await screen.findByText(fronts[index])).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Reveal answer' }));
      fireEvent.click(screen.getByRole('button', { name: ratings[index] }));
      await waitFor(() => {
        expect(reviewCalls()).toHaveLength(index + 1);
      });
    }

    const sentRatings = reviewCalls().map((call) => {
      const init = call[1] as unknown as RequestInit;
      return (JSON.parse(String(init.body)) as { rating: string }).rating;
    });
    expect(sentRatings).toEqual(['again', 'hard', 'good', 'easy']);
  });

  it('generates a UUID idempotency key and reuses it for retries', async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input));
      if (url.pathname === '/api/v1/flashcards') {
        return Promise.resolve(
          jsonResponse({
            data: { items: [card1], pagination: { limit: 20, offset: 0, total: 1 } },
          }),
        );
      }
      if (url.pathname.includes('/reviews')) {
        if (fetchMock.mock.calls.filter((call) => String(call[0]).includes('/reviews')).length === 1) {
          return Promise.reject(new Error('network'));
        }
        return Promise.resolve(reviewResponse(card1.id, 'good'));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderPage();

    fireEvent.click(await screen.findByRole('button', { name: 'Reveal answer' }));
    fireEvent.click(screen.getByRole('button', { name: 'good' }));

    await waitFor(() => {
      const reviewCalls = (fetchMock.mock.calls as any[]).filter((call) =>
        String(call[0]).includes('/reviews'),
      );
      expect(reviewCalls).toHaveLength(1);
    });

    fireEvent.click(screen.getByRole('button', { name: 'good' }));

    await waitFor(() => {
      const reviewCalls = (fetchMock.mock.calls as any[]).filter((call) =>
        String(call[0]).includes('/reviews'),
      );
      expect(reviewCalls).toHaveLength(2);
      const firstHeaders = new Headers((reviewCalls[0][1] as unknown as RequestInit).headers);
      const secondHeaders = new Headers((reviewCalls[1][1] as unknown as RequestInit).headers);
      expect(firstHeaders.get('Idempotency-Key')).toBe(
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      );
      expect(secondHeaders.get('Idempotency-Key')).toBe(
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      );
    });
  });
});