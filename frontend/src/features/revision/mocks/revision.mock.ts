import type { RevisionPlanDetail } from '../types';

/**
 * Clearly labelled mock revision plans for demonstration when VITE_USE_MOCK_DATA=true.
 */
export const MOCK_REVISION_PLANS: RevisionPlanDetail[] = [
  {
    id: 'a10e5531-2776-4cde-9421-fd0c74dcc931',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    title: 'Biology review plan',
    start_date: '2026-12-24',
    end_date: '2026-12-31',
    target_date: null,
    status: 'active',
    created_at: '2026-12-24T10:50:00Z',
    tasks: [
      {
        id: '80475370-0024-47b6-a52b-297410b808a7',
        title: 'Review cell membrane notes',
        task_type: 'review_notes',
        scheduled_for: '2026-12-24',
        status: 'pending',
        lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
      },
      {
        id: '91586481-1135-48c7-b63c-308521c919b8',
        title: 'Complete cell structure quiz',
        task_type: 'take_quiz',
        scheduled_for: '2026-12-26',
        status: 'completed',
        lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
        completed_at: '2026-12-26T10:00:00Z',
      },
      {
        id: 'a2697592-2246-49d8-c74d-419632da20c9',
        title: 'Review due Biology flashcards',
        task_type: 'review_flashcards',
        scheduled_for: '2026-12-27',
        status: 'pending',
        lecture_id: null,
      },
    ],
  },
];
