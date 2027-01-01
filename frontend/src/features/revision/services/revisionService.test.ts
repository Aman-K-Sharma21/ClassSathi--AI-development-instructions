import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAccessToken } from '@/services/apiClient';
import {
  generateRevisionPlan,
  listRevisionPlans,
  updateRevisionTaskStatus,
} from './revisionService';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const subjectId = '11111111-1111-4111-8111-111111111111';
const lectureId = '22222222-2222-4222-8222-222222222222';
const planId = '33333333-3333-4333-8333-333333333333';
const taskId = '44444444-4444-4444-8444-444444444444';

afterEach(() => {
  setAccessToken(null);
  vi.unstubAllGlobals();
});

describe('revision service requests', () => {
  it('lists plans with status, subject, and pagination', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          items: [
            {
              id: planId,
              subject_id: subjectId,
              title: 'Revision plan',
              start_date: '2026-12-28',
              end_date: '2027-01-03',
              target_date: null,
              status: 'active',
              total_tasks: 2,
              pending_tasks: 1,
              completed_tasks: 1,
              created_at: '2026-12-28T10:00:00Z',
              updated_at: '2026-12-28T10:00:00Z',
            },
          ],
          pagination: { limit: 20, offset: 0, total: 1 },
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await listRevisionPlans({
      status: 'active',
      subjectId,
      limit: 20,
      offset: 0,
    });

    expect(result.items[0].title).toBe('Revision plan');
    const url = new URL(fetchMock.mock.calls[0]?.[0] as string);
    expect(url.searchParams.get('status')).toBe('active');
    expect(url.searchParams.get('subject_id')).toBe(subjectId);
    expect(url.searchParams.get('limit')).toBe('20');
  });

  it('generates a plan with optional subject, lecture, and horizon', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          id: planId,
          subject_id: subjectId,
          title: 'Revision plan',
          start_date: '2026-12-28',
          end_date: '2027-01-03',
          target_date: null,
          status: 'active',
          total_tasks: 1,
          pending_tasks: 1,
          completed_tasks: 0,
          created_at: '2026-12-28T10:00:00Z',
          updated_at: '2026-12-28T10:00:00Z',
          tasks: [
            {
              id: taskId,
              title: 'Review weak topic',
              task_type: 'review_weak_topic',
              priority: 'high',
              description: 'Revise this lecture.',
              scheduled_for: '2026-12-28',
              status: 'pending',
              position: 0,
              completed_at: null,
              lecture_id: lectureId,
              lecture_title: 'Cell structure',
              topic_key: `lecture:${lectureId.replace(/-/g, '')}`,
            },
          ],
          created_tasks: 1,
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await generateRevisionPlan({
      subjectId,
      lectureId,
      horizonDays: 14,
    });

    expect(result.created_tasks).toBe(1);
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.method).toBe('POST');
    const body = JSON.parse(String(init.body));
    expect(body.subject_id).toBe(subjectId);
    expect(body.lecture_id).toBe(lectureId);
    expect(body.horizon_days).toBe(14);
  });

  it('updates a task status', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          id: taskId,
          title: 'Review weak topic',
          task_type: 'review_weak_topic',
          priority: 'high',
          description: 'Revise this lecture.',
          scheduled_for: '2026-12-28',
          status: 'completed',
          position: 0,
          completed_at: '2026-12-28T11:00:00Z',
          lecture_id: lectureId,
          lecture_title: 'Cell structure',
          topic_key: null,
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('test-access-token');

    const result = await updateRevisionTaskStatus(taskId, 'completed');

    expect(result.status).toBe('completed');
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.method).toBe('PATCH');
    const body = JSON.parse(String(init.body));
    expect(body).toEqual({ status: 'completed' });
  });
});