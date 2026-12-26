import type { Subject } from '../types';

/**
 * Clearly labelled mock subjects for UI demonstration when VITE_USE_MOCK_DATA=true.
 * Kept isolated from subjectService.ts so mock mode can be toggled off cleanly.
 */
export const MOCK_SUBJECTS: Subject[] = [
  {
    id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    name: 'Biology',
    description: 'Cell biology, genetics, and membrane transport.',
    color: '#2E7D32',
    created_at: '2026-12-24T10:00:00Z',
    updated_at: '2026-12-24T10:00:00Z',
  },
  {
    id: '9e2d8a14-7b1f-4d91-81a3-4b90e3d19a11',
    name: 'Data Structures & Algorithms',
    description: 'Trees, graphs, dynamic programming, and complexity analysis.',
    color: '#2563EB',
    created_at: '2026-12-22T08:30:00Z',
    updated_at: '2026-12-23T14:15:00Z',
  },
  {
    id: '4c1b7e55-8a04-4f66-b022-1c84a2f7d902',
    name: 'Linear Algebra',
    description: 'Vector spaces, eigenvalues, and matrix decompositions.',
    color: '#7C3AED',
    created_at: '2026-12-20T09:00:00Z',
    updated_at: '2026-12-20T09:00:00Z',
  },
];
