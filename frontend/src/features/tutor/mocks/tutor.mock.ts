import type { ChatMessageItem, ChatSession } from '../types';

/**
 * Clearly labelled mock tutor sessions and messages for demonstration when
 * VITE_USE_MOCK_DATA=true. Never presented as real AI output.
 */
export const MOCK_TUTOR_SESSIONS: ChatSession[] = [
  {
    id: 'a76d120b-0491-4139-8be7-f75d09fb6b49',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Cell membranes & transport',
    created_at: '2026-12-24T10:15:00Z',
    updated_at: '2026-12-24T10:16:00Z',
  },
  {
    id: 'b82c910a-5e32-4411-9c10-22446688aabb',
    subject_id: '9e2d8a14-7b1f-4d91-81a3-4b90e3d19a11',
    title: 'BFS vs DFS complexity',
    created_at: '2026-12-23T14:00:00Z',
    updated_at: '2026-12-23T14:05:00Z',
  },
];

export const MOCK_TUTOR_MESSAGES: Record<string, ChatMessageItem[]> = {
  'a76d120b-0491-4139-8be7-f75d09fb6b49': [
    {
      id: '2ab17677-7567-4e31-bdba-6dcaef8002ba',
      role: 'user',
      content: 'What does the cell membrane do?',
      created_at: '2026-12-24T10:15:30Z',
    },
    {
      id: 'f0309e1d-3e59-4839-9b9f-eb125dc0a554',
      role: 'assistant',
      content:
        'The cell membrane controls what enters and leaves the cell, helping maintain internal balance (homeostasis). [Demo mock response — not live AI output.]',
      citations: [
        {
          lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
          start_seconds: 30.0,
          end_seconds: 42.0,
        },
      ],
      created_at: '2026-12-24T10:16:00Z',
    },
  ],
  'b82c910a-5e32-4411-9c10-22446688aabb': [
    {
      id: '11111111-2222-4333-8444-555555555501',
      role: 'user',
      content: 'When should I choose BFS instead of DFS?',
      created_at: '2026-12-23T14:02:00Z',
    },
    {
      id: '11111111-2222-4333-8444-555555555502',
      role: 'assistant',
      content:
        'Use BFS when you need the shortest path in an unweighted graph because it explores level by level using a queue. [Demo mock response — not live AI output.]',
      citations: [
        {
          lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
          start_seconds: 0.0,
          end_seconds: 9.5,
        },
      ],
      created_at: '2026-12-23T14:02:20Z',
    },
  ],
};
