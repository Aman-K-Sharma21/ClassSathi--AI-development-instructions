import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import {
  createTutorConversation,
  listTutorConversations,
  listTutorMessages,
  submitTutorMessage,
} from './tutorService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const conversationId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('tutor API requests', () => {
  it('creates a conversation', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          data: {
            id: conversationId,
            lecture_id: lectureId,
            title: null,
            created_at: '2026-12-28T12:00:00Z',
            updated_at: '2026-12-28T12:00:00Z',
          },
        },
        201,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await createTutorConversation(lectureId, { title: 'Help' });
    expect(result.id).toBe(conversationId);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ title: 'Help' });
  });

  it('lists conversations with lecture filter and pagination', async () => {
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

    const result = await listTutorConversations({
      lectureId,
      limit: 10,
      offset: 0,
    });
    expect(result.pagination.total).toBe(0);
    const url = new URL(fetchMock.mock.calls[0]?.[0] as string);
    expect(url.searchParams.get('lecture_id')).toBe(lectureId);
  });

  it('lists messages', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              id: '33333333-3333-4333-8333-333333333333',
              role: 'assistant',
              content: 'Answer',
              source_refs: [],
              created_at: '2026-12-28T12:01:00Z',
            },
          ],
          pagination: { limit: 20, offset: 0, total: 1 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listTutorMessages(conversationId, {
      limit: 20,
      offset: 0,
    });
    expect(result.items[0].role).toBe('assistant');
  });

  it('submits a question and returns an exchange', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse(
        {
          data: {
            user_message: {
              id: '44444444-4444-4444-8444-444444444444',
              role: 'user',
              content: 'Question?',
              source_refs: [],
              created_at: '2026-12-28T12:00:00Z',
            },
            assistant_message: {
              id: '55555555-5555-4555-8555-555555555555',
              role: 'assistant',
              content: 'Answer.',
              source_refs: [
                {
                  passage_id: 'P1',
                  source_type: 'transcript',
                  source_refs: [{ start_seconds: 1, end_seconds: 2 }],
                  start_seconds: 1,
                  end_seconds: 2,
                },
              ],
              created_at: '2026-12-28T12:00:01Z',
            },
            has_relevant_context: true,
          },
        },
        201,
      ),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await submitTutorMessage(conversationId, 'Question?');
    expect(result.has_relevant_context).toBe(true);
    expect(result.assistant_message.source_refs).toHaveLength(1);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({ question: 'Question?' });
  });
});