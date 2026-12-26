import type {
  Lecture,
  LectureProcessingState,
  LectureTranscript,
} from '../types';

/**
 * Clearly labelled mock lectures, processing states, and transcripts for
 * demonstration when VITE_USE_MOCK_DATA=true.
 */
export const MOCK_LECTURES: Lecture[] = [
  {
    id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Cell structure',
    description: 'Week 1 — Prokaryotic vs. eukaryotic cells and organelles.',
    recorded_at: '2026-12-23T09:00:00Z',
    processing_status: 'ready',
    created_at: '2026-12-24T10:05:00Z',
    updated_at: '2026-12-24T10:15:00Z',
  },
  {
    id: 'c8f12e44-19a3-48d2-a7b0-55d8f0219c10',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Cell membrane & transport',
    description: 'Week 2 — Phospholipid bilayer, osmosis, and active transport.',
    recorded_at: '2026-12-24T09:00:00Z',
    processing_status: 'generating_notes',
    created_at: '2026-12-24T10:20:00Z',
    updated_at: '2026-12-24T10:25:00Z',
  },
  {
    id: '3a7e4b21-4e92-4a2b-9d1a-90d11c8a0e32',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Cellular respiration',
    description: 'Week 3 — Glycolysis and the Krebs cycle.',
    recorded_at: null,
    processing_status: 'awaiting_upload',
    created_at: '2026-12-25T08:00:00Z',
    updated_at: '2026-12-25T08:00:00Z',
  },
  {
    id: '8d9c3012-b44e-4c9a-9f18-112233445566',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Mitosis & cell cycle',
    description: 'Sample failed processing state for UI demonstration.',
    recorded_at: '2026-12-25T09:30:00Z',
    processing_status: 'failed',
    created_at: '2026-12-25T10:00:00Z',
    updated_at: '2026-12-25T10:05:00Z',
  },
  {
    id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    subject_id: '9e2d8a14-7b1f-4d91-81a3-4b90e3d19a11',
    title: 'Graph traversal: BFS & DFS',
    description: 'Shortest paths, connected components, and complexity.',
    recorded_at: '2026-12-22T11:00:00Z',
    processing_status: 'ready',
    created_at: '2026-12-22T12:10:00Z',
    updated_at: '2026-12-22T12:25:00Z',
  },
];

export const MOCK_PROCESSING_STATES: Record<string, LectureProcessingState> = {
  '627b3195-ec09-4c7a-8dcb-899422968b6d': {
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    processing_status: 'ready',
    processing_stage: 'ready',
    processing_attempt: 1,
    processing_updated_at: '2026-12-24T10:15:00Z',
    error: null,
  },
  'c8f12e44-19a3-48d2-a7b0-55d8f0219c10': {
    lecture_id: 'c8f12e44-19a3-48d2-a7b0-55d8f0219c10',
    processing_status: 'generating_notes',
    processing_stage: 'generating_notes',
    processing_attempt: 1,
    processing_updated_at: '2026-12-24T10:25:00Z',
    error: null,
  },
  '3a7e4b21-4e92-4a2b-9d1a-90d11c8a0e32': {
    lecture_id: '3a7e4b21-4e92-4a2b-9d1a-90d11c8a0e32',
    processing_status: 'awaiting_upload',
    processing_stage: 'awaiting_upload',
    processing_attempt: 0,
    processing_updated_at: '2026-12-25T08:00:00Z',
    error: null,
  },
  '8d9c3012-b44e-4c9a-9f18-112233445566': {
    lecture_id: '8d9c3012-b44e-4c9a-9f18-112233445566',
    processing_status: 'failed',
    processing_stage: 'transcribing',
    processing_attempt: 1,
    processing_updated_at: '2026-12-25T10:05:00Z',
    error: {
      code: 'processing_failed',
      message: 'Lecture processing failed. (Mock demo state)',
    },
  },
  '71fa0b33-92cd-46c0-b122-0f123456789a': {
    lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    processing_status: 'ready',
    processing_stage: 'ready',
    processing_attempt: 1,
    processing_updated_at: '2026-12-22T12:25:00Z',
    error: null,
  },
};

export const MOCK_TRANSCRIPTS: Record<string, LectureTranscript> = {
  '627b3195-ec09-4c7a-8dcb-899422968b6d': {
    id: '4fc2157e-50fc-4dcf-aa27-b6b92b15cedd',
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    language: 'en',
    text:
      'The cell is the basic unit of life. All living organisms are composed of one or more cells. Inside eukaryotic cells, membrane-bound organelles carry out specialized functions such as energy production and protein synthesis.',
    segments: [
      {
        start_seconds: 0.0,
        end_seconds: 3.2,
        text: 'The cell is the basic unit of life.',
      },
      {
        start_seconds: 3.2,
        end_seconds: 8.6,
        text: 'All living organisms are composed of one or more cells.',
      },
      {
        start_seconds: 8.6,
        end_seconds: 16.4,
        text: 'Inside eukaryotic cells, membrane-bound organelles carry out specialized functions such as energy production and protein synthesis.',
      },
    ],
    created_at: '2026-12-24T10:09:00Z',
  },
  '71fa0b33-92cd-46c0-b122-0f123456789a': {
    id: '9a02145b-331d-4d0e-9b22-abc123456789',
    lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    language: 'en',
    text:
      'Breadth-first search explores a graph level by level using a queue, which guarantees the shortest path in unweighted graphs. Depth-first search uses recursion or an explicit stack to explore as far as possible along each branch before backtracking.',
    segments: [
      {
        start_seconds: 0.0,
        end_seconds: 9.5,
        text: 'Breadth-first search explores a graph level by level using a queue, which guarantees the shortest path in unweighted graphs.',
      },
      {
        start_seconds: 9.5,
        end_seconds: 19.0,
        text: 'Depth-first search uses recursion or an explicit stack to explore as far as possible along each branch before backtracking.',
      },
    ],
    created_at: '2026-12-22T12:18:00Z',
  },
};
