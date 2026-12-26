import type { LectureNote } from '../types';

/**
 * Clearly labelled mock lecture notes for demonstration when VITE_USE_MOCK_DATA=true.
 * Never present mock records as real AI-generated output.
 */
export const MOCK_NOTES: LectureNote[] = [
  {
    id: 'a57bb3c2-9cc6-42fb-946e-66ac8139042e',
    lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
    summary:
      'Cells are the basic structural and functional units of life. Eukaryotic cells organize specialized metabolic and genetic processes inside membrane-bound organelles.',
    key_points: [
      'Every living organism consists of one or more cells.',
      'Prokaryotic cells lack a membrane-bound nucleus, whereas eukaryotic cells contain one.',
      'Mitochondria generate ATP and ribosomes synthesize proteins from mRNA.',
    ],
    definitions: [
      {
        term: 'Cell',
        definition: 'The basic structural and functional unit of all living organisms.',
      },
      {
        term: 'Organelle',
        definition:
          'A specialized membrane-bound structure within a eukaryotic cell that performs a specific function.',
      },
    ],
    source_refs: [
      { start_seconds: 0.0, end_seconds: 3.2 },
      { start_seconds: 8.6, end_seconds: 16.4 },
    ],
    created_at: '2026-12-24T10:10:00Z',
  },
  {
    id: 'b29aa814-12ef-4d1c-8d19-11223344aabb',
    lecture_id: '71fa0b33-92cd-46c0-b122-0f123456789a',
    summary:
      'BFS and DFS are fundamental graph traversal strategies differing in frontier ordering (queue vs. stack/recursion) and shortest-path guarantees.',
    key_points: [
      'BFS visits vertices in increasing order of edge distance from the source.',
      'DFS explores deeply along each branch before backtracking and is useful for cycle detection and topological sorting.',
      'Both run in O(V + E) time using adjacency lists.',
    ],
    definitions: [
      {
        term: 'Breadth-First Search (BFS)',
        definition:
          'A level-order graph traversal algorithm backed by a FIFO queue.',
      },
      {
        term: 'Depth-First Search (DFS)',
        definition:
          'A graph traversal algorithm that explores as far as possible along each branch before backtracking.',
      },
    ],
    source_refs: [
      { start_seconds: 0.0, end_seconds: 9.5 },
      { start_seconds: 9.5, end_seconds: 19.0 },
    ],
    created_at: '2026-12-22T12:22:00Z',
  },
];
