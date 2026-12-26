import type {
  QuizAttemptResult,
  QuizDetail,
  QuizSummary,
} from '../types';

/**
 * Clearly labelled mock quizzes for UI demonstration when VITE_USE_MOCK_DATA=true.
 * Official quiz scoring is strictly owned by the backend in live mode.
 */
export const MOCK_QUIZ_SUMMARIES: QuizSummary[] = [
  {
    id: 'ea4c3ae7-e68a-42db-a176-6ed6bbb32f94',
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    title: 'Cell structure review',
    question_count: 3,
    created_at: '2026-12-24T10:20:00Z',
  },
  {
    id: 'f5b12c88-334d-4d91-9b00-998877665544',
    lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    title: 'Graph traversal check',
    question_count: 2,
    created_at: '2026-12-22T12:30:00Z',
  },
];

export const MOCK_QUIZ_DETAILS: Record<string, QuizDetail> = {
  'ea4c3ae7-e68a-42db-a176-6ed6bbb32f94': {
    id: 'ea4c3ae7-e68a-42db-a176-6ed6bbb32f94',
    title: 'Cell structure review',
    questions: [
      {
        id: '9e46f9f8-5147-4861-8aca-07fe9f448d9f',
        position: 0,
        question_type: 'multiple_choice',
        prompt: 'What surrounds the cell and controls what enters and leaves?',
        options: ['Cell membrane', 'Ribosome', 'Centriole', 'Golgi vesicle'],
        explanation: null,
      },
      {
        id: '2a14c55b-0a1b-4c2d-8e3f-112233445501',
        position: 1,
        question_type: 'multiple_choice',
        prompt: 'Which organelle is primarily responsible for ATP generation?',
        options: ['Lysosome', 'Mitochondrion', 'Nucleolus', 'Cell wall'],
        explanation: null,
      },
      {
        id: '3b25d66c-1b2c-4d3e-9f4a-112233445502',
        position: 2,
        question_type: 'multiple_choice',
        prompt: 'Which cellular feature distinguishes eukaryotes from prokaryotes?',
        options: [
          'Presence of DNA',
          'Plasma membrane',
          'Membrane-bound nucleus',
          'Ribosomes',
        ],
        explanation: null,
      },
    ],
  },
  'f5b12c88-334d-4d91-9b00-998877665544': {
    id: 'f5b12c88-334d-4d91-9b00-998877665544',
    title: 'Graph traversal check',
    questions: [
      {
        id: '4c36e77d-2c3d-4e4f-8a5b-112233445503',
        position: 0,
        question_type: 'multiple_choice',
        prompt: 'Which data structure does Breadth-First Search (BFS) use?',
        options: ['Stack', 'FIFO Queue', 'Min-Heap', 'Union-Find'],
        explanation: null,
      },
      {
        id: '5d47f88e-3d4e-4f5a-9b6c-112233445504',
        position: 1,
        question_type: 'multiple_choice',
        prompt: 'What is the time complexity of BFS using an adjacency list?',
        options: ['O(V)', 'O(E)', 'O(V + E)', 'O(V * E)'],
        explanation: null,
      },
    ],
  },
};

/** Static placeholder demo attempt result (never computed in browser). */
export const MOCK_DEMO_RESULT: QuizAttemptResult = {
  id: '0cb4496e-dc44-40ed-9b51-88a94dbed72c',
  quiz_id: 'ea4c3ae7-e68a-42db-a176-6ed6bbb32f94',
  status: 'submitted',
  score: 66.7,
  correct_count: 2,
  question_count: 3,
  answers: [
    {
      question_id: '9e46f9f8-5147-4861-8aca-07fe9f448d9f',
      answer: 'Cell membrane',
      is_correct: true,
      points_awarded: 1.0,
    },
    {
      question_id: '2a14c55b-0a1b-4c2d-8e3f-112233445501',
      answer: 'Mitochondrion',
      is_correct: true,
      points_awarded: 1.0,
    },
    {
      question_id: '3b25d66c-1b2c-4d3e-9f4a-112233445502',
      answer: 'Ribosomes',
      is_correct: false,
      points_awarded: 0.0,
    },
  ],
  submitted_at: '2026-12-24T10:30:00Z',
};
