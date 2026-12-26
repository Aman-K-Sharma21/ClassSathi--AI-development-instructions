import type { FlashcardItem } from '../types';

/**
 * Clearly labelled mock flashcards for UI demonstration when VITE_USE_MOCK_DATA=true.
 */
export const MOCK_FLASHCARDS: FlashcardItem[] = [
  {
    id: '2dd46221-2afc-4612-9f7a-f1e2c32fa98e',
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    front: 'What is a cell?',
    back: 'The basic structural and functional unit of all living organisms.',
    due_at: '2026-12-25T10:00:00Z',
    source_refs: [{ start_seconds: 0.0, end_seconds: 3.2 }],
  },
  {
    id: '3ee57332-3bfd-4723-8f8b-g2f3d43fb09f',
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    front: 'What is the main role of mitochondria?',
    back: 'Mitochondria generate ATP (cellular energy) through cellular respiration.',
    due_at: '2026-12-25T11:00:00Z',
    source_refs: [{ start_seconds: 8.6, end_seconds: 16.4 }],
  },
  {
    id: '4ff68443-4cfe-4834-9a9c-h3g4e54gc10a',
    lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    front: 'Why does BFS guarantee shortest paths in unweighted graphs?',
    back: 'Because its FIFO queue explores vertices in increasing order of edge distance from the source.',
    due_at: '2026-12-26T09:00:00Z',
    source_refs: [{ start_seconds: 0.0, end_seconds: 9.5 }],
  },
];
