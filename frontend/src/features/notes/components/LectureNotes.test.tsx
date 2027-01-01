import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import { lectureKeys } from '@/features/lectures/hooks/useLectures';
import type {
  Lecture,
  LectureProcessing,
  LectureProcessingStatus,
  LectureTranscript,
} from '@/features/lectures/types';
import type { LectureNote, NoteSourceRef } from '../types';
import { LectureNotes } from './LectureNotes';

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '44444444-4444-4444-8444-444444444444';
const noteId1 = '66666666-6666-4666-8666-666666666661';
const noteId2 = '66666666-6666-4666-8666-666666666662';

const baseLecture: Lecture = {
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

const noteV1: LectureNote = {
  id: noteId1,
  lecture_id: lectureId,
  summary: 'Cells are the basic units of life.',
  key_points: [
    'Cells contain specialized structures.',
    'Cells need energy to work.',
  ],
  definitions: [{ term: 'cell', definition: 'The basic unit of life.' }],
  source_refs: [{ start_seconds: 1, end_seconds: 3 }],
  created_at: '2026-12-27T10:00:00Z',
};

const noteV2: LectureNote = {
  id: noteId2,
  lecture_id: lectureId,
  summary: 'A newer generated summary for the lecture.',
  key_points: ['A new key point.'],
  definitions: [],
  source_refs: [{ start_seconds: 4, end_seconds: 7 }],
  created_at: '2026-12-28T12:00:00Z',
};

const defaultNotesById: Record<string, LectureNote> = {
  [noteId1]: noteV1,
  [noteId2]: noteV2,
};

type MockReply = { status?: number; body: unknown } | Error;
type ListReply = MockReply | Promise<Response>;

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function toResponse(reply: MockReply): Promise<Response> {
  if (reply instanceof Error) {
    return Promise.reject(reply);
  }
  return Promise.resolve(jsonResponse(reply.body, reply.status ?? 200));
}

function processing(
  status: LectureProcessingStatus,
  overrides: Partial<LectureProcessing> = {},
): LectureProcessing {
  return {
    lecture_id: lectureId,
    processing_status: status,
    processing_stage: status === 'ready' ? 'notes_complete' : status,
    processing_attempt: status === 'awaiting_upload' ? 0 : 1,
    processing_updated_at: '2026-12-28T12:00:00Z',
    error:
      status === 'failed'
        ? { code: 'processing_failed', message: 'Lecture processing failed.' }
        : null,
    ...overrides,
  };
}

function processingReply(
  status: LectureProcessingStatus,
  overrides: Partial<LectureProcessing> = {},
): MockReply {
  return { body: { data: processing(status, overrides) } };
}

function listData(
  items: LectureNote[],
  total = items.length,
  limit = 5,
  offset = 0,
): MockReply {
  return {
    body: {
      data: {
        items,
        pagination: { limit, offset, total },
      },
    },
  };
}

function emptyList(): MockReply {
  return listData([], 0);
}

function errorReply(
  status: number,
  code: string,
  message: string,
): MockReply {
  return {
    status,
    body: {
      error: {
        code,
        message,
        details: null,
        request_id: 'req_notes',
      },
    },
  };
}

function acceptedGeneration(): MockReply {
  return {
    status: 202,
    body: {
      data: {
        lecture_id: lectureId,
        status: 'queued',
        status_url: `/api/v1/lectures/${lectureId}/processing`,
      },
    },
  };
}

function makeNote(index: number): LectureNote {
  const id = `10000000-0000-4000-8000-${String(index).padStart(12, '0')}`;
  return {
    ...noteV1,
    id,
    summary: `Summary for note version ${index}.`,
    created_at: `2026-12-20T10:0${index}:00Z`,
  };
}

interface RenderNotesOptions {
  lectureStatus?: LectureProcessingStatus;
  processingReplies?: MockReply[];
  transcriptReplies?: MockReply[];
  notesList?:
    | MockReply[]
    | ((url: URL, callIndex: number) => ListReply);
  detailReplies?: Record<string, MockReply[]>;
  generateReplies?: MockReply[];
  generateHandler?: (
    url: URL,
    init: RequestInit,
  ) => Promise<Response>;
  onNavigateToSource?: (source: NoteSourceRef) => void;
}

function renderNotes({
  lectureStatus = 'ready',
  processingReplies = [processingReply(lectureStatus)],
  transcriptReplies = [{ body: { data: transcript } }],
  notesList = [emptyList()],
  detailReplies = {},
  generateReplies = [acceptedGeneration()],
  generateHandler,
  onNavigateToSource = vi.fn(),
}: RenderNotesOptions = {}) {
  let processingIndex = 0;
  let transcriptIndex = 0;
  let listIndex = 0;
  let generateIndex = 0;
  let generateCalls = 0;
  const detailIndices: Record<string, number> = {};

  const fetchMock = vi.fn(
    (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      const pathname = url.pathname;
      const method = init?.method ?? 'GET';

      if (
        method === 'GET' &&
        pathname.endsWith(`/lectures/${lectureId}/processing`)
      ) {
        const reply =
          processingReplies[
            Math.min(processingIndex, processingReplies.length - 1)
          ]!;
        processingIndex += 1;
        return toResponse(reply);
      }

      if (
        method === 'GET' &&
        pathname.endsWith(`/lectures/${lectureId}/transcript`)
      ) {
        const reply =
          transcriptReplies[
            Math.min(transcriptIndex, transcriptReplies.length - 1)
          ]!;
        transcriptIndex += 1;
        return toResponse(reply);
      }

      if (
        method === 'GET' &&
        pathname.endsWith(`/lectures/${lectureId}/notes`)
      ) {
        if (typeof notesList === 'function') {
          const reply = notesList(url, listIndex);
          listIndex += 1;
          if (reply instanceof Promise) {
            return reply;
          }
          return toResponse(reply);
        }
        const reply =
          notesList[Math.min(listIndex, notesList.length - 1)] ?? emptyList();
        listIndex += 1;
        return toResponse(reply);
      }

      if (method === 'POST' && pathname.endsWith(`/lectures/${lectureId}/notes/generate`)) {
        generateCalls += 1;
        if (generateHandler) {
          return generateHandler(url, init ?? {});
        }
        const reply =
          generateReplies[
            Math.min(generateIndex, generateReplies.length - 1)
          ]!;
        generateIndex += 1;
        return toResponse(reply);
      }

      if (method === 'GET' && pathname.includes('/notes/')) {
        const id = decodeURIComponent(pathname.split('/').pop() ?? '');
        const replies = detailReplies[id];
        if (replies && replies.length > 0) {
          const detailIndex = detailIndices[id] ?? 0;
          detailIndices[id] = detailIndex + 1;
          return toResponse(replies[Math.min(detailIndex, replies.length - 1)]!);
        }
        const note = defaultNotesById[id] ?? {
          ...noteV1,
          id,
          summary: `Summary for ${id}.`,
        };
        return toResponse({ body: { data: note } });
      }

      return Promise.reject(new Error(`Unexpected ${method} ${url}`));
    },
  );
  vi.stubGlobal('fetch', fetchMock);
  setAccessToken('test-access-token');
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  const view = render(
    <QueryClientProvider client={queryClient}>
      <LectureNotes
        lecture={{ ...baseLecture, processing_status: lectureStatus }}
        subjectName="Biology"
        onNavigateToSource={onNavigateToSource}
      />
    </QueryClientProvider>,
  );

  const calls = (pathSuffix: string, method?: string) =>
    fetchMock.mock.calls
      .map(([input, init]) => ({
        url: new URL(String(input)),
        init: init ?? {},
      }))
      .filter(
        ({ url, init }) =>
          url.pathname.endsWith(pathSuffix) &&
          (!method || (init.method ?? 'GET') === method),
      );

  return {
    fetchMock,
    queryClient,
    onNavigateToSource,
    processingCalls: () => calls(`/lectures/${lectureId}/processing`, 'GET').length,
    transcriptCalls: () => calls(`/lectures/${lectureId}/transcript`, 'GET').length,
    notesListCalls: () => calls(`/lectures/${lectureId}/notes`, 'GET'),
    generateCalls: () =>
      calls(`/lectures/${lectureId}/notes/generate`, 'POST'),
    generateCallCount: () => generateCalls,
    detailCalls: () =>
      fetchMock.mock.calls
        .map(([input, init]) => ({
          url: new URL(String(input)),
          init: init ?? {},
        }))
        .filter(
          ({ url, init }) =>
            url.pathname.includes('/notes/') &&
            !url.pathname.endsWith('/notes') &&
            (init.method ?? 'GET') === 'GET',
        ),
    ...view,
  };
}

async function refreshProcessing(queryClient: QueryClient) {
  await act(async () => {
    await queryClient.invalidateQueries({
      queryKey: lectureKeys.processing(lectureId),
    });
  });
}

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('LectureNotes generation and version history', () => {
  it('renders the notes workspace, returned versions, and the auto-opened newest note detail', async () => {
    const onNavigateToSource = vi.fn();
    const { notesListCalls, detailCalls } = renderNotes({
      notesList: [listData([noteV1], 1)],
      onNavigateToSource,
    });

    expect(
      await screen.findByRole('heading', { name: 'Notes and summaries' }),
    ).toBeTruthy();
    expect(screen.getByText('Cell structure · Biology')).toBeTruthy();
    expect(await screen.findByText('1 version')).toBeTruthy();

    const versions = screen.getByRole('list', { name: 'Note versions' });
    const versionItems = within(versions).getAllByRole('listitem');
    expect(versionItems).toHaveLength(1);
    expect(versionItems[0]?.textContent).toContain('2 key points');
    expect(versionItems[0]?.textContent).toContain(
      'Definitions included (1)',
    );
    expect(versionItems[0]?.textContent).toContain(noteV1.summary);

    expect(await screen.findByText('Note reading')).toBeTruthy();
    expect(await screen.findByRole('heading', { name: 'Definitions' })).toBeTruthy();
    expect(screen.getByText('cell')).toBeTruthy();
    expect(screen.getByText('The basic unit of life.')).toBeTruthy();

    await waitFor(() => {
      expect(detailCalls().length).toBeGreaterThanOrEqual(1);
    });
    expect(detailCalls()[0]?.url.pathname).toBe(
      `/api/v1/notes/${noteId1}`,
    );
    expect(notesListCalls()[0]?.url.searchParams.get('limit')).toBe('5');
    expect(notesListCalls()[0]?.url.searchParams.get('offset')).toBe('0');

    const sourceButton = await screen.findByRole('button', {
      name: /View in transcript/,
    });
    fireEvent.click(sourceButton);
    expect(onNavigateToSource).toHaveBeenCalledWith({
      start_seconds: 1,
      end_seconds: 3,
    });
  });

  it('shows multiple note versions and displays definitions only when the opened note returns them', async () => {
    renderNotes({
      notesList: [listData([noteV2, noteV1], 2)],
    });

    expect(await screen.findByText('2 versions')).toBeTruthy();
    const versions = screen.getByRole('list', { name: 'Note versions' });
    const items = within(versions).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]?.textContent).toContain('No definitions');
    expect(items[1]?.textContent).toContain('Definitions included (1)');

    // The newest note (without definitions) opens automatically.
    expect((await screen.findAllByText(noteV2.summary)).length).toBeGreaterThanOrEqual(1);
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /View in transcript/ }).length).toBe(1);
    });
    expect(screen.queryByRole('heading', { name: 'Definitions' })).toBeNull();

    fireEvent.click(within(items[1]!).getByRole('button', { name: 'Open note' }));

    expect(await screen.findByRole('heading', { name: 'Definitions' })).toBeTruthy();
    expect(screen.getByText('cell')).toBeTruthy();
    expect(screen.getByText('The basic unit of life.')).toBeTruthy();
  });

  it('supports backend pagination with limit and offset', async () => {
    const firstPageNotes = [1, 2, 3, 4, 5].map(makeNote);
    const secondPageNotes = [6, 7].map(makeNote);

    renderNotes({
      notesList: (url) => {
        const offset = Number(url.searchParams.get('offset') ?? '0');
        return offset === 0
          ? listData(firstPageNotes, 7, 5, 0)
          : listData(secondPageNotes, 7, 5, offset);
      },
    });

    expect(await screen.findByText('Page 1 of 2')).toBeTruthy();
    expect(screen.getByText('Showing 1–5 of 7')).toBeTruthy();
    const nextButton = screen.getByRole('button', { name: 'Next' });
    expect(nextButton).toHaveProperty('disabled', false);
    expect(screen.getByRole('button', { name: 'Previous' })).toHaveProperty(
      'disabled',
      true,
    );

    fireEvent.click(nextButton);

    expect(await screen.findByText('Page 2 of 2')).toBeTruthy();
    expect(screen.getByText('Showing 6–7 of 7')).toBeTruthy();
    expect(
      (await screen.findAllByText('Summary for note version 6.')).length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('button', { name: 'Previous' })).toHaveProperty(
      'disabled',
      false,
    );
    expect(screen.getByRole('button', { name: 'Next' })).toHaveProperty(
      'disabled',
      true,
    );
  });

  it('shows a notes loading state and a useful empty state', async () => {
    let resolveList!: (response: Response) => void;
    renderNotes({
      notesList: () =>
        new Promise<Response>((resolve) => {
          resolveList = resolve;
        }),
    });

    expect(
      await screen.findByRole('status', { name: 'Loading notes' }),
    ).toBeTruthy();

    resolveList(jsonResponse({ data: { items: [], pagination: { limit: 5, offset: 0, total: 0 } } }));

    expect(await screen.findByText('No notes yet')).toBeTruthy();
    expect(
      screen.getByText(/Generate notes to create the first version/),
    ).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Generate notes' })).toHaveProperty(
        'disabled',
        false,
      );
    });
  });

  it('shows all returned key points and preserves the generated wording', async () => {
    const longNote: LectureNote = {
      ...noteV1,
      summary: 'First line of the generated summary.\nSecond line stays intact.',
      key_points: ['Point one exactly as returned.', 'Point two exactly as returned.'],
    };
    renderNotes({
      notesList: [listData([longNote], 1)],
      detailReplies: { [noteId1]: [{ body: { data: longNote } }] },
    });

    expect(
      (await screen.findAllByText(/First line of the generated summary/)).length,
    ).toBeGreaterThanOrEqual(1);
    const keyPoints = await screen.findByRole('list', { name: 'Key points' });
    const items = within(keyPoints).getAllByRole('listitem');
    expect(items.map((item) => item.textContent)).toEqual([
      'Point one exactly as returned.',
      'Point two exactly as returned.',
    ]);
  });
});

describe('LectureNotes generation availability and lifecycle', () => {
  it('guides the student to upload when no recording exists and disables generation', async () => {
    const { transcriptCalls } = renderNotes({
      lectureStatus: 'awaiting_upload',
      processingReplies: [processingReply('awaiting_upload')],
    });

    expect(await screen.findByText('No notes yet')).toBeTruthy();
    expect(
      screen.getByText(/Upload a recording first\. Notes can be generated after the transcript is ready/),
    ).toBeTruthy();
    expect(
      screen.getByRole('link', { name: 'Lecture audio' }).getAttribute('href'),
    ).toBe('#lecture-audio-heading');
    expect(screen.getByRole('button', { name: 'Generate notes' })).toHaveProperty(
      'disabled',
      true,
    );
    expect(transcriptCalls()).toBe(0);
  });

  it('shows the real active status and stage, disables generation, and labels old versions as history', async () => {
    const { transcriptCalls } = renderNotes({
      lectureStatus: 'queued',
      processingReplies: [
        processingReply('queued', { processing_stage: 'queued_notes' }),
      ],
      notesList: [listData([noteV1], 1)],
    });

    expect(await screen.findByText('1 version')).toBeTruthy();
    expect(await screen.findByText('Stage: Waiting to generate notes')).toBeTruthy();
    expect(screen.getByText('Queued')).toBeTruthy();
    expect(
      screen.getByText(/Generation is unavailable while processing is in progress/),
    ).toBeTruthy();
    expect(
      screen.getByText(/shown as history\. New notes will appear after processing is ready/),
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Generate new version' })).toHaveProperty(
      'disabled',
      true,
    );
    expect(transcriptCalls()).toBe(0);
  });

  it('disables generation when the ready lecture transcript is not available', async () => {
    renderNotes({
      lectureStatus: 'ready',
      processingReplies: [processingReply('ready')],
      transcriptReplies: [
        errorReply(
          409,
          'processing_not_complete',
          'Lecture processing is not complete.',
        ),
      ],
    });

    expect(
      await screen.findByText(/A valid transcript is required before notes can be generated/),
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Generate notes' })).toHaveProperty(
      'disabled',
      true,
    );
  });

  it('submits include_definitions true by default and shows queued state without claiming success', async () => {
    const { generateCalls, generateCallCount } = renderNotes({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
      ],
      notesList: [listData([noteV1], 1)],
      generateReplies: [acceptedGeneration()],
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    expect(screen.getByLabelText('Include definitions')).toHaveProperty(
      'checked',
      true,
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'Generate new version' }),
    );

    await waitFor(() => {
      expect(generateCallCount()).toBe(1);
    });
    const call = generateCalls()[0]!;
    expect(JSON.parse(String(call.init.body))).toEqual({
      include_definitions: true,
    });
    expect(call.url.pathname).toBe(
      `/api/v1/lectures/${lectureId}/notes/generate`,
    );

    expect(await screen.findByText('Queued')).toBeTruthy();
    expect(
      screen.getByText(/The notes request is in progress\. Notes are not ready yet/),
    ).toBeTruthy();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Generate new version' })).toHaveProperty(
      'disabled',
      true,
    );
  });

  it('submits include_definitions false when the option is unchecked', async () => {
    const { generateCalls, generateCallCount } = renderNotes({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
      ],
      notesList: [listData([noteV1], 1)],
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    fireEvent.click(screen.getByLabelText('Include definitions'));
    expect(screen.getByLabelText('Include definitions')).toHaveProperty(
      'checked',
      false,
    );
    fireEvent.click(
      screen.getByRole('button', { name: 'Generate new version' }),
    );

    await waitFor(() => {
      expect(generateCallCount()).toBe(1);
    });
    expect(JSON.parse(String(generateCalls()[0]!.init.body))).toEqual({
      include_definitions: false,
    });
  });

  it('prevents duplicate generation submissions while the request is pending', async () => {
    let resolveGenerate!: (response: Response) => void;
    const { generateCallCount } = renderNotes({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
      ],
      notesList: [listData([noteV1], 1)],
      generateHandler: () =>
        new Promise<Response>((resolve) => {
          resolveGenerate = resolve;
        }),
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    const button = screen.getByRole('button', { name: 'Generate new version' });
    fireEvent.click(button);
    fireEvent.click(button);

    expect(
      await screen.findByRole('button', { name: 'Requesting notes…' }),
    ).toHaveProperty('disabled', true);
    expect(generateCallCount()).toBe(1);

    await act(async () => {
      resolveGenerate(
        jsonResponse(
          {
            data: {
              lecture_id: lectureId,
              status: 'queued',
              status_url: `/api/v1/lectures/${lectureId}/processing`,
            },
          },
          202,
        ),
      );
    });

    expect(generateCallCount()).toBe(1);
    expect(await screen.findByText('Queued')).toBeTruthy();
  });

  it('shows queued and generating states, then claims success only after the refreshed list returns a new note record', async () => {
    let resolveConfirmation!: (response: Response) => void;
    let listCall = 0;
    const { notesListCalls, queryClient } = renderNotes({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
        processingReply('generating_notes'),
        processingReply('ready'),
      ],
      notesList: (url) => {
        listCall += 1;
        if (listCall === 1) {
          return Promise.resolve(
            jsonResponse({
              data: {
                items: [noteV1],
                pagination: { limit: 5, offset: 0, total: 1 },
              },
            }),
          );
        }
        return new Promise<Response>((resolve) => {
          resolveConfirmation = resolve;
          void url;
        });
      },
      detailReplies: {
        [noteId2]: [{ body: { data: noteV2 } }],
      },
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    fireEvent.click(
      screen.getByRole('button', { name: 'Generate new version' }),
    );
    expect(await screen.findByText('Queued')).toBeTruthy();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();

    await refreshProcessing(queryClient);
    expect(await screen.findByText('Generating notes')).toBeTruthy();
    expect(
      screen.getByText(/The server is generating notes from the latest transcript/),
    ).toBeTruthy();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();

    await refreshProcessing(queryClient);
    await waitFor(() => {
      expect(notesListCalls().length).toBeGreaterThanOrEqual(2);
    });

    // Processing is ready, but no note record has returned yet.
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();

    await act(async () => {
      resolveConfirmation(
        jsonResponse({
          data: {
            items: [noteV2, noteV1],
            pagination: { limit: 5, offset: 0, total: 2 },
          },
        }),
      );
    });

    expect(
      await screen.findByText(
        /Notes generation finished\. A new note version was returned by the server and is open below\./,
      ),
    ).toBeTruthy();
    expect(await screen.findByText('2 versions')).toBeTruthy();
    expect(
      (await screen.findAllByText(/A newer generated summary for the lecture/))
        .length,
    ).toBeGreaterThanOrEqual(1);
    await waitFor(() => {
      expect(screen.getAllByText(noteV2.summary).length).toBeGreaterThanOrEqual(1);
    });
  });

  it('does not claim success when processing becomes ready but no new note record is returned', async () => {
    const { queryClient } = renderNotes({
      processingReplies: [
        processingReply('ready'),
        processingReply('queued'),
        processingReply('ready'),
      ],
      notesList: [listData([noteV1], 1)],
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    fireEvent.click(
      screen.getByRole('button', { name: 'Generate new version' }),
    );
    await screen.findByText('Queued');
    await refreshProcessing(queryClient);

    expect(
      await screen.findByText(/no new note record was returned by the server/),
    ).toBeTruthy();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();
    expect(screen.getByText('1 version')).toBeTruthy();
  });

  it('refreshes the notes list when a reloaded active job reaches ready', async () => {
    let listCall = 0;
    const { queryClient, notesListCalls, transcriptCalls } = renderNotes({
      lectureStatus: 'queued',
      processingReplies: [
        processingReply('queued'),
        processingReply('ready'),
      ],
      notesList: () => {
        listCall += 1;
        return listCall === 1
          ? listData([noteV1], 1)
          : listData([noteV2, noteV1], 2);
      },
    });

    expect(await screen.findByText('1 version')).toBeTruthy();
    expect(await screen.findByText('Queued')).toBeTruthy();
    expect(
      screen.getByRole('button', { name: 'Generate new version' }),
    ).toHaveProperty('disabled', true);
    expect(transcriptCalls()).toBe(0);

    await refreshProcessing(queryClient);

    expect(await screen.findByText('2 versions')).toBeTruthy();
    await waitFor(() => {
      expect(notesListCalls().length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();
    await waitFor(() => {
      expect(transcriptCalls()).toBe(1);
    });
  });

  it('shows a processing status outage as a warning and keeps the last known active state', async () => {
    renderNotes({
      lectureStatus: 'queued',
      processingReplies: [new TypeError('Failed to fetch')],
    });

    expect(
      await screen.findByText(/Could not check the latest processing status/),
    ).toBeTruthy();
    expect(screen.getByText('Queued (last known state)')).toBeTruthy();
    expect(screen.queryByText('New notes cannot be generated yet')).toBeNull();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();
  });

  it.each([
    [
      errorReply(409, 'transcript_not_ready', 'A valid transcript is required.'),
      /A valid transcript is required before notes can be generated/,
    ],
    [
      errorReply(409, 'processing_in_progress', 'Lecture processing is already in progress.'),
      /Lecture processing is already in progress/,
    ],
    [
      errorReply(422, 'validation_error', 'Invalid request.'),
      /could not accept this notes request/,
    ],
    [
      errorReply(429, 'rate_limited', 'Too many requests.'),
      /AI service is rate limited/,
    ],
    [
      errorReply(502, 'bad_gateway', 'Invalid provider response.'),
      /invalid response/,
    ],
    [
      errorReply(503, 'provider_unavailable', 'Provider unavailable.'),
      /temporarily unavailable/,
    ],
    [
      errorReply(504, 'provider_timeout', 'Provider timeout.'),
      /timed out/,
    ],
  ])(
    'shows an understandable generation failure and preserves previous notes',
    async (reply, expectedMessage) => {
      const { generateCallCount } = renderNotes({
        processingReplies: [
          processingReply('ready'),
          processingReply('ready'),
        ],
        notesList: [listData([noteV1], 1)],
        generateReplies: [reply],
      });

      await screen.findByText('1 version');
      await waitFor(() => {
        expect(
          screen.getByRole('button', { name: 'Generate new version' }),
        ).toHaveProperty('disabled', false);
      });

      fireEvent.click(
        screen.getByRole('button', { name: 'Generate new version' }),
      );

      expect(await screen.findByText(expectedMessage)).toBeTruthy();
      expect(screen.getByText('1 version')).toBeTruthy();
      expect(screen.getAllByText(noteV1.summary).length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/Notes generation finished/)).toBeNull();
      expect(generateCallCount()).toBe(1);
    },
  );

  it('does not retry or fake success when the generation request has a network outage', async () => {
    const { generateCallCount } = renderNotes({
      notesList: [listData([noteV1], 1)],
      generateReplies: [new TypeError('Failed to fetch')],
    });

    await screen.findByText('1 version');
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: 'Generate new version' }),
      ).toHaveProperty('disabled', false);
    });

    fireEvent.click(
      screen.getByRole('button', { name: 'Generate new version' }),
    );

    expect(
      await screen.findByText(/Could not reach ClassSathi to request notes/),
    ).toBeTruthy();
    expect(screen.queryByText(/Notes generation finished/)).toBeNull();
    expect(screen.getByText('1 version')).toBeTruthy();
    expect(generateCallCount()).toBe(1);
  });

  it('shows a list error with a manual retry', async () => {
    renderNotes({
      notesList: [
        errorReply(404, 'not_found', 'Lecture not found.'),
        listData([noteV1], 1),
      ],
    });

    expect(
      await screen.findByText('Notes are not available for this lecture.'),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    expect(await screen.findByText('1 version')).toBeTruthy();
  });
});
