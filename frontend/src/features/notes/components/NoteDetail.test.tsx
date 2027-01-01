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
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import type { LectureTranscript } from '@/features/lectures/types';
import type { LectureNote } from '../types';
import { NoteDetail } from './NoteDetail';

const lectureId = '44444444-4444-4444-8444-444444444444';
const noteId = '66666666-6666-4666-8666-666666666666';

const note: LectureNote = {
  id: noteId,
  lecture_id: lectureId,
  summary: 'Cells are the basic units of life.',
  key_points: [
    'Cells contain specialized structures.',
    'Cells need energy to work.',
  ],
  definitions: [{ term: 'cell', definition: 'The basic unit of life.' }],
  source_refs: [{ start_seconds: 1, end_seconds: 3 }],
  created_at: '2026-12-28T12:00:00Z',
};

const transcript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: lectureId,
  language: 'en',
  text: 'Cells are the basic units of life. They need energy.',
  segments: [
    {
      start_seconds: 0,
      end_seconds: 4,
      text: 'Cells are the basic units of life.',
    },
    {
      start_seconds: 4,
      end_seconds: 8,
      text: 'They need energy.',
    },
  ],
  created_at: '2026-12-28T11:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderDetail({
  noteReplies = [{ body: { data: note }, status: 200 }],
  transcriptValue = transcript,
  onNavigateToSource = vi.fn(),
}: {
  noteReplies?: Array<{ body: unknown; status: number }>;
  transcriptValue?: LectureTranscript | null;
  onNavigateToSource?: (source: { start_seconds: number; end_seconds: number }) => void;
} = {}) {
  let index = 0;
  const fetchMock = vi.fn(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      if (
        (init?.method ?? 'GET') === 'GET' &&
        url.pathname.endsWith(`/notes/${noteId}`)
      ) {
        const reply = noteReplies[Math.min(index, noteReplies.length - 1)]!;
        index += 1;
        return Promise.resolve(jsonResponse(reply.body, reply.status));
      }
      return Promise.reject(new Error(`Unexpected ${url}`));
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return {
    fetchMock,
    onNavigateToSource,
    ...render(
      <QueryClientProvider client={queryClient}>
        <NoteDetail
          noteId={noteId}
          lectureTitle="Cell structure"
          subjectName="Biology"
          transcript={transcriptValue}
          onNavigateToSource={onNavigateToSource}
        />
      </QueryClientProvider>,
    ),
  };
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('NoteDetail', () => {
  it('shows a loading state, then renders summary, key points, definitions, metadata and source navigation', async () => {
    let resolveResponse!: (response: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveResponse = resolve;
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const onNavigateToSource = vi.fn();

    render(
      <QueryClientProvider client={queryClient}>
        <NoteDetail
          noteId={noteId}
          lectureTitle="Cell structure"
          subjectName="Biology"
          transcript={transcript}
          onNavigateToSource={onNavigateToSource}
        />
      </QueryClientProvider>,
    );

    expect(
      screen.getByRole('status', { name: 'Loading note' }),
    ).toBeTruthy();

    resolveResponse(jsonResponse({ data: note }));

    expect(await screen.findByText(note.summary)).toBeTruthy();
    expect(screen.getAllByText('Cell structure').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Biology')).toBeTruthy();
    expect(screen.getByText(/Saved/)).toBeTruthy();

    const keyPoints = screen.getByRole('list', { name: 'Key points' });
    expect(keyPoints.textContent).toContain(note.key_points[0]);
    expect(keyPoints.textContent).toContain(note.key_points[1]);

    expect(screen.getByText('Definitions')).toBeTruthy();
    expect(screen.getByText('cell')).toBeTruthy();
    expect(screen.getByText('The basic unit of life.')).toBeTruthy();

    const sourceButton = screen.getByRole('button', {
      name: /View in transcript/,
    });
    fireEvent.click(sourceButton);
    expect(onNavigateToSource).toHaveBeenCalledWith({
      start_seconds: 1,
      end_seconds: 3,
    });
    expect(screen.queryByText(/No matching transcript segment/)).toBeNull();
  });

  it('hides definitions when absent and shows non-matching source references as text only', async () => {
    renderDetail({
      noteReplies: [
        {
          body: {
            data: {
              ...note,
              definitions: [],
              source_refs: [{ start_seconds: 20, end_seconds: 25 }],
            },
          },
          status: 200,
        },
      ],
    });

    expect(await screen.findByText(note.summary)).toBeTruthy();
    expect(
      screen.queryByRole('heading', { name: 'Definitions' }),
    ).toBeNull();
    expect(screen.queryByText('cell')).toBeNull();

    expect(screen.getByText('00:00:20 – 00:00:25')).toBeTruthy();
    expect(
      screen.getByText('No matching transcript segment.'),
    ).toBeTruthy();
    expect(
      screen.queryByRole('button', { name: /View in transcript/ }),
    ).toBeNull();
  });

  it('renders HTML-like note content as escaped React text', async () => {
    const unsafe =
      '<script>alert("x")</script><img src=x onerror="alert(1)">';
    const { container } = renderDetail({
      noteReplies: [
        {
          body: {
            data: {
              ...note,
              summary: unsafe,
              key_points: [unsafe],
              definitions: [{ term: unsafe, definition: unsafe }],
            },
          },
          status: 200,
        },
      ],
    });

    expect(
      (await screen.findAllByText(/alert\("x"\)/)).length,
    ).toBeGreaterThanOrEqual(1);
    expect(container.querySelector('script')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent).toContain(unsafe);
  });

  it('shows a 404 error and retries the detail request manually', async () => {
    const { fetchMock } = renderDetail({
      noteReplies: [
        {
          status: 404,
          body: {
            error: {
              code: 'not_found',
              message: 'Note not found.',
              details: null,
              request_id: 'req_note_missing',
            },
          },
        },
        { status: 200, body: { data: note } },
      ],
    });

    expect(
      await screen.findByText(
        'This note version was not found. It may no longer be available.',
      ),
    ).toBeTruthy();
    expect(screen.getByText(/Request ID: req_note_missing/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(await screen.findByText(note.summary)).toBeTruthy();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });
  });
});
