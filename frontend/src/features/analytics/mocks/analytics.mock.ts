import type { AnalyticsOverview, TopicMasteryItem } from '../types';

/**
 * Clearly labelled mock analytics matching docs/api-contract.md Sections 10 & 11.
 * Never presented as real student progress.
 */
export const MOCK_ANALYTICS_OVERVIEW: AnalyticsOverview = {
  period: {
    from: '2026-12-01T00:00:00Z',
    to: '2027-01-01T00:00:00Z',
  },
  subjects_count: 3,
  lectures_count: 8,
  ready_lectures_count: 6,
  quiz_attempts: 12,
  average_quiz_score: 76.25,
  flashcard_reviews: 84,
  due_flashcards: 9,
  weak_topics_count: 4,
  ai_usage: {
    input_tokens: 18000,
    output_tokens: 3200,
    transcription_seconds: 540,
    quota_remaining_tokens: 8200,
    quota_remaining_transcription_seconds: 900,
  },
};

export const MOCK_TOPICS: TopicMasteryItem[] = [
  {
    topic_key: 'cell_membrane',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    mastery_score: 0.42,
    evidence_count: 5,
    weak_reason: 'low_recent_quiz_score',
    last_assessed_at: '2026-12-24T10:45:00Z',
  },
  {
    topic_key: 'mitochondria_atp',
    subject_id: '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3',
    mastery_score: 0.84,
    evidence_count: 8,
    weak_reason: null,
    last_assessed_at: '2026-12-25T09:10:00Z',
  },
  {
    topic_key: 'bfs_shortest_path',
    subject_id: '9e2d8a14-7b1f-4d91-81a3-4b90e3d19a11',
    mastery_score: 0.68,
    evidence_count: 6,
    weak_reason: null,
    last_assessed_at: '2026-12-23T14:20:00Z',
  },
  {
    topic_key: 'dfs_backtracking',
    subject_id: '9e2d8a14-7b1f-4d91-81a3-4b90e3d19a11',
    mastery_score: 0.51,
    evidence_count: 4,
    weak_reason: 'low_recent_quiz_score',
    last_assessed_at: '2026-12-23T16:00:00Z',
  },
];
