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
import {
  MemoryRouter,
  Route,
  Routes,
} from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import type { Lecture, LectureTranscript } from '@/features/lectures/types';
import type {
  TutorConversation,
  TutorMessage,
  TutorMessageExchange,
} from '../types';
import { TutorPage } from './TutorPage';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';
const conversationA = '33333333-3333-4333-8333-333333333333';
const conversationB = '44444444-4444-4444-8444-444444444444';

const lecture: Lecture = {
  id: lectureId,
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: null,
  processing_status: 'ready',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-28T12:00:00Z',
};

const transcript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: lectureId,
  language: 'en',
  text: 'Cells are the basic units of life.',
  segments: [
    { start_seconds: 1, end_seconds: 4, text: 'Cells are the basic units of life.' },
  ],
  created_at: '2026-12-28T12:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse(
    { error: { code, message, details: null, request_id: 'req_test' } },
    status,
  );
}

function conversation(id: string, title: string): TutorConversation {
  return {
    id,
    lecture_id: lectureId,
    title,
    created_at: '2026-12-28T12:00:00Z',
    updated_at: '2026-12-28T12:00:00Z',
  };
}

function message(
  id: string,
  role: 'user' | 'assistant',
  content: string,
  sourceRefs: TutorMessage['source_refs'] = [],
): TutorMessage {
  return {
    id,
    role,
    content,
    source_refs: sourceRefs,
    created_at: '2026-12-28T12:00:00Z',
  };
}

function renderPage(initialPath = `/tutor?lectureId=${lectureId}`) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[initialPath]}>
          <Routes>
            <Route path="/tutor" element={<TutorPage />} />
            <Route
              path="/lectures/:lectureId"
              element={<div>Lecture workspace route</div>}
            />
            <Route path="/lectures" element={<div>Lectures route</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

function isSubjectList(url: URL): boolean {
  return url.pathname.endsWith('/subjects');
}

function isLectureDetail(url: URL, id: string): boolean {
  return url.pathname.endsWith(`/lectures/${id}`);
}

function isTranscript(url: URL, id: string): boolean {
  return url.pathname.endsWith(`/lectures/${id}/transcript`);
}

function isConversationList(url: URL): boolean {
  return url.pathname.endsWith('/tutor/conversations');
}

function isMessageList(url: URL, id: string): boolean {
  return url.pathname.endsWith(`/tutor/conversations/${id}/messages`);
}

function isCreateConversation(url: URL, id: string): boolean {
  return url.pathname.endsWith(`/lectures/${id}/tutor/conversations`);
}

let fetchMock: ReturnType<typeof vi.fn>;

function setupFetch(options?: {
  conversations?: TutorConversation[];
  messagesByConversation?: Record<string, TutorMessage[]>;
  transcript?: LectureTranscript | null;
  submitResponse?: TutorMessageExchange | { status: number; code: string; message: string };
  createResponse?: TutorConversation;
  submitDeferred?: { promise: Promise<Response>; resolve: (value: Response) => void };
}) {
  const conversations = options?.conversations ?? [conversation(conversationA, 'First')];
  const messagesByConversation = options?.messagesByConversation ?? {
    [conversationA]: [],
  };
  const messagesState: Record<string, TutorMessage[]> = Object.fromEntries(
    Object.entries(messagesByConversation).map(([key, value]) => [
      key,
      [...value],
    ]),
  );
  const transcriptValue = options?.transcript === undefined ? transcript : options.transcript;

  fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const method = init?.method ?? 'GET';

    if (method === 'GET' && isSubjectList(url)) {
      return Promise.resolve(jsonResponse({ data: { items: [], pagination: { limit: 100, offset: 0, total: 0 } } }));
    }

    if (method === 'GET' && isLectureDetail(url, lectureId)) {
      return Promise.resolve(jsonResponse({ data: lecture }));
    }

    if (method === 'GET' && isTranscript(url, lectureId)) {
      if (transcriptValue === null) {
        return Promise.resolve(errorResponse(404, 'not_found', 'No transcript.'));
      }
      return Promise.resolve(jsonResponse({ data: transcriptValue }));
    }

    if (method === 'GET' && isConversationList(url)) {
      return Promise.resolve(
        jsonResponse({ data: { items: conversations, pagination: { limit: 20, offset: 0, total: conversations.length } } }),
      );
    }

    if (method === 'GET' && url.pathname.match(/\/tutor\/conversations\/[^/]+$/) && !url.pathname.endsWith('/messages')) {
      const id = url.pathname.split('/').pop()!;
      const found = conversations.find((item) => item.id === id);
      return Promise.resolve(jsonResponse({ data: found ?? conversation(id, 'Conversation') }));
    }

    for (const [id, messages] of Object.entries(messagesState)) {
      if (method === 'GET' && isMessageList(url, id)) {
        return Promise.resolve(
          jsonResponse({ data: { items: messages, pagination: { limit: 20, offset: 0, total: messages.length } } }),
        );
      }
    }

    if (method === 'POST' && isCreateConversation(url, lectureId)) {
      const created = options?.createResponse ?? conversation(conversationB, 'New conversation');
      return Promise.resolve(jsonResponse({ data: created }, 201));
    }

    if (method === 'POST') {
      const match = url.pathname.match(/\/tutor\/conversations\/([^/]+)\/messages$/);
      if (match) {
        const conversationId = match[1];
        if (options?.submitDeferred) {
          return options.submitDeferred.promise;
        }
        if (options?.submitResponse && 'status' in options.submitResponse) {
          return Promise.resolve(
            errorResponse(
              options.submitResponse.status,
              options.submitResponse.code,
              options.submitResponse.message,
            ),
          );
        }
        const exchange: TutorMessageExchange = (options?.submitResponse as TutorMessageExchange) ?? {
          user_message: message('user-1', 'user', 'Question?'),
          assistant_message: message('assistant-1', 'assistant', 'Answer.', [
            {
              passage_id: 'P1',
              source_type: 'transcript',
              source_refs: [{ start_seconds: 1, end_seconds: 4 }],
              start_seconds: 1,
              end_seconds: 4,
            },
          ]),
          has_relevant_context: true,
        };
        if (!messagesState[conversationId]) messagesState[conversationId] = [];
        messagesState[conversationId].push(
          exchange.user_message,
          exchange.assistant_message,
        );
        return Promise.resolve(jsonResponse({ data: exchange }, 201));
      }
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

describe('TutorPage', () => {
  it('renders conversations and selects an existing conversation', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First'), conversation(conversationB, 'Second')],
      messagesByConversation: {
        [conversationA]: [message('m1', 'user', 'Hello')],
        [conversationB]: [message('m2', 'assistant', 'Hi there')],
      },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    expect(await screen.findByRole('button', { name: /First/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Second/i })).toBeTruthy();
    expect(await screen.findByText('Hello')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Second/i }));
    expect(await screen.findByText('Hi there')).toBeTruthy();
  });

  it('creates a lecture-scoped conversation', async () => {
    setupFetch({ conversations: [] });

    renderPage();

    const createButton = await screen.findByRole('button', { name: 'New conversation' });
    fireEvent.click(createButton);

    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([input, init]) => {
        const url = new URL(String(input));
        return (init?.method ?? 'GET') === 'POST' && url.pathname.endsWith(`/lectures/${lectureId}/tutor/conversations`);
      })).toBe(true);
    });

    expect(await screen.findByText('New conversation')).toBeTruthy();
  });

  it('sends a question and renders the assistant response, context label, and source reference', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      submitResponse: {
        user_message: message('u1', 'user', 'Question?'),
        assistant_message: message('a1', 'assistant', 'Answer.', [
          {
            passage_id: 'P1',
            source_type: 'transcript',
            source_refs: [{ start_seconds: 1, end_seconds: 4 }],
            start_seconds: 1,
            end_seconds: 4,
          },
        ]),
        has_relevant_context: true,
      },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('Answer.')).toBeTruthy();
    expect(screen.getAllByText('Answered using relevant lecture context.').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: /View in transcript/i })).toBeTruthy();
    expect((textarea as HTMLTextAreaElement).value).toBe('');
  });

  it('disables send while a request is pending', async () => {
    const deferred = {
      promise: new Promise<Response>(() => {}),
      resolve: () => {},
    };
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      submitDeferred: deferred,
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Sending…' })).toHaveProperty('disabled', true);
    });
  });

  it('preserves typed text after a failed request', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      submitResponse: { status: 503, code: 'service_unavailable', message: 'Unavailable.' },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(screen.getByText('The AI provider is temporarily unavailable.')).toBeTruthy();
    });
    expect((textarea as HTMLTextAreaElement).value).toBe('Question?');
  });

  it('shows provider rate-limit errors', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      submitResponse: { status: 429, code: 'rate_limited', message: 'Too many.' },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    await waitFor(() => {
      expect(screen.getByText('The AI provider is rate limited. Wait a moment and try again.')).toBeTruthy();
    });
  });

  it('toggles mobile conversation history', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const toggle = screen.getByRole('button', { name: 'Show' });
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Hide' })).toBeTruthy();
  });

  it('navigates to the matching transcript segment for a source reference', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      submitResponse: {
        user_message: message('u1', 'user', 'Question?'),
        assistant_message: message('a1', 'assistant', 'Answer.', [
          {
            passage_id: 'P1',
            source_type: 'transcript',
            source_refs: [{ start_seconds: 1, end_seconds: 4 }],
            start_seconds: 1,
            end_seconds: 4,
          },
        ]),
        has_relevant_context: true,
      },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    const viewButton = await screen.findByRole('button', { name: /View in transcript/i });
    fireEvent.click(viewButton);

    await waitFor(() => {
      expect(screen.getByText('Lecture workspace route')).toBeTruthy();
    });
  });

  it('shows a non-navigable timestamp when no transcript segment matches', async () => {
    setupFetch({
      conversations: [conversation(conversationA, 'First')],
      messagesByConversation: { [conversationA]: [] },
      transcript: {
        ...transcript,
        segments: [{ start_seconds: 10, end_seconds: 12, text: 'Other.' }],
      },
      submitResponse: {
        user_message: message('u1', 'user', 'Question?'),
        assistant_message: message('a1', 'assistant', 'Answer.', [
          {
            passage_id: 'P1',
            source_type: 'transcript',
            source_refs: [{ start_seconds: 1, end_seconds: 4 }],
            start_seconds: 1,
            end_seconds: 4,
          },
        ]),
        has_relevant_context: false,
      },
    });

    renderPage(`/tutor?lectureId=${lectureId}&conversationId=${conversationA}`);

    const textarea = await screen.findByLabelText('Ask a question');
    fireEvent.change(textarea, { target: { value: 'Question?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByText('Answer.')).toBeTruthy();
    expect(screen.getAllByText('No relevant lecture context was found.').length).toBeGreaterThan(0);
    expect(screen.getByText('No matching transcript segment')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /View in transcript/i })).toBeNull();
  });
});