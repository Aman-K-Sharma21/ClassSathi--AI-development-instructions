import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import {
  detectLearningGaps,
  listLearningGaps,
} from './learningGapService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('learning gap API requests', () => {
  it('lists gaps with subject, classification, and pagination', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              topic_key: 'lecture:abc',
              topic_name: 'Cell structure',
              subject_id: subjectId,
              mastery_score: 0.4,
              classification: 'weak',
              evidence_count: 3,
              quiz_evidence_count: null,
              flashcard_evidence_count: null,
              weak_reason: 'low_quiz_accuracy',
              last_assessed_at: '2026-12-28T12:00:00Z',
            },
          ],
          pagination: { limit: 20, offset: 0, total: 1 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listLearningGaps({
      subjectId,
      classification: 'weak',
      limit: 20,
      offset: 0,
    });

    expect(result.items[0].classification).toBe('weak');
    const url = new URL(fetchMock.mock.calls[0]?.[0] as string);
    expect(url.searchParams.get('subject_id')).toBe(subjectId);
    expect(url.searchParams.get('classification')).toBe('weak');
    expect(url.searchParams.get('limit')).toBe('20');
  });

  it('detects gaps with optional subject and lecture filters', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              topic_key: 'lecture:def',
              topic_name: 'Membrane transport',
              subject_id: subjectId,
              mastery_score: 0.9,
              classification: 'strong',
              evidence_count: 2,
              quiz_evidence_count: 2,
              flashcard_evidence_count: 0,
              weak_reason: null,
              last_assessed_at: null,
            },
          ],
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await detectLearningGaps({
      subjectId,
      lectureId,
    });

    expect(result.items[0].classification).toBe('strong');
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(init.body))).toEqual({
      subject_id: subjectId,
      lecture_id: lectureId,
    });
  });

  it('detects gaps without a request body when no filters are provided', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: { items: [] } }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await detectLearningGaps();

    expect(result.items).toHaveLength(0);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.body).toBeUndefined();
  });

  it('parses all classifications and insufficient evidence', async () => {
    const classifications = [
      'weak',
      'developing',
      'strong',
      'insufficient_evidence',
    ] as const;

    for (const classification of classifications) {
      const fetchMock = vi.fn().mockResolvedValue(
        jsonResponse({
          data: {
            items: [
              {
                topic_key: `topic-${classification}`,
                topic_name: classification,
                subject_id: null,
                mastery_score: classification === 'weak' ? 0.2 : 0.8,
                classification,
                evidence_count: classification === 'insufficient_evidence' ? 1 : 3,
                quiz_evidence_count: null,
                flashcard_evidence_count: null,
                weak_reason: classification === 'weak' ? 'low_quiz_accuracy' : null,
                last_assessed_at: null,
              },
            ],
            pagination: { limit: 20, offset: 0, total: 1 },
          },
        }),
      );
      vi.stubGlobal('fetch', fetchMock);
      setAccessToken('test-access-token');

      const result = await listLearningGaps({ limit: 20, offset: 0 });
      expect(result.items[0].classification).toBe(classification);
    }
  });
});