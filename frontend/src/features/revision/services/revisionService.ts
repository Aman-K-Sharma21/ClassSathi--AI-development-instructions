import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  GenerateRevisionPlanInput,
  RevisionPlanDetail,
  RevisionPlanGeneratedData,
  RevisionPlanListData,
  RevisionPlanListParams,
  RevisionPlanSummary,
  RevisionTask,
  RevisionTaskStatus,
} from '../types';

function plansPath(): string {
  return '/revision/plans';
}

function planPath(planId: string): string {
  return `/revision/plans/${encodeURIComponent(planId)}`;
}

function taskPath(taskId: string): string {
  return `/revision/tasks/${encodeURIComponent(taskId)}`;
}

function generatePath(): string {
  return '/revision/plans/generate';
}

function normalizeSubjectId(
  value: RevisionPlanListParams | GenerateRevisionPlanInput,
): string | undefined {
  return value.subjectId ?? value.subject_id;
}

function normalizeLectureId(input: GenerateRevisionPlanInput): string | undefined {
  return input.lectureId ?? input.lecture_id;
}

function normalizeHorizon(input: GenerateRevisionPlanInput): number | undefined {
  return input.horizonDays ?? input.horizon_days;
}

function parseTask(value: unknown): RevisionTask {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    typeof value.title !== 'string' ||
    typeof value.task_type !== 'string' ||
    (value.priority !== 'high' && value.priority !== 'normal') ||
    typeof value.description !== 'string' ||
    typeof value.scheduled_for !== 'string' ||
    (value.status !== 'pending' &&
      value.status !== 'completed' &&
      value.status !== 'skipped') ||
    typeof value.position !== 'number' ||
    !Number.isInteger(value.position) ||
    value.position < 0 ||
    (value.completed_at !== null && typeof value.completed_at !== 'string') ||
    (value.lecture_id !== null && typeof value.lecture_id !== 'string') ||
    (value.lecture_title !== null && typeof value.lecture_title !== 'string') ||
    (value.topic_key !== null && typeof value.topic_key !== 'string')
  ) {
    throw new Error('The server returned an invalid revision task.');
  }

  return {
    id: value.id,
    title: value.title,
    task_type: value.task_type,
    priority: value.priority,
    description: value.description,
    scheduled_for: value.scheduled_for,
    status: value.status,
    position: value.position,
    completed_at: value.completed_at,
    lecture_id: value.lecture_id,
    lecture_title: value.lecture_title,
    topic_key: value.topic_key,
  };
}

function parseSummary(value: unknown): RevisionPlanSummary {
  if (
    !isRecord(value) ||
    typeof value.id !== 'string' ||
    (value.subject_id !== null && typeof value.subject_id !== 'string') ||
    typeof value.title !== 'string' ||
    typeof value.start_date !== 'string' ||
    typeof value.end_date !== 'string' ||
    (value.target_date !== null && typeof value.target_date !== 'string') ||
    (value.status !== 'active' &&
      value.status !== 'completed' &&
      value.status !== 'archived') ||
    typeof value.total_tasks !== 'number' ||
    !Number.isInteger(value.total_tasks) ||
    value.total_tasks < 0 ||
    typeof value.pending_tasks !== 'number' ||
    !Number.isInteger(value.pending_tasks) ||
    value.pending_tasks < 0 ||
    typeof value.completed_tasks !== 'number' ||
    !Number.isInteger(value.completed_tasks) ||
    value.completed_tasks < 0 ||
    typeof value.created_at !== 'string' ||
    typeof value.updated_at !== 'string'
  ) {
    throw new Error('The server returned an invalid revision plan.');
  }

  return {
    id: value.id,
    subject_id: value.subject_id,
    title: value.title,
    start_date: value.start_date,
    end_date: value.end_date,
    target_date: value.target_date,
    status: value.status,
    total_tasks: value.total_tasks,
    pending_tasks: value.pending_tasks,
    completed_tasks: value.completed_tasks,
    created_at: value.created_at,
    updated_at: value.updated_at,
  };
}

export function parseRevisionPlanDetail(value: unknown): RevisionPlanDetail {
  const summary = parseSummary(value);
  if (!isRecord(value) || !Array.isArray(value.tasks)) {
    throw new Error('The server returned an invalid revision plan detail.');
  }

  return {
    ...summary,
    tasks: value.tasks.map(parseTask),
  };
}

export function parseRevisionPlanGeneratedData(
  value: unknown,
): RevisionPlanGeneratedData {
  const detail = parseRevisionPlanDetail(value);
  if (!isRecord(value) || typeof value.created_tasks !== 'number' || !Number.isInteger(value.created_tasks) || value.created_tasks < 0) {
    throw new Error('The server returned an invalid generated revision plan.');
  }

  return {
    ...detail,
    created_tasks: value.created_tasks,
  };
}

export function parseRevisionPlanListData(value: unknown): RevisionPlanListData {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    throw new Error('The server returned an invalid revision plan list.');
  }

  const pagination = value.pagination;
  if (
    !isRecord(pagination) ||
    typeof pagination.limit !== 'number' ||
    !Number.isInteger(pagination.limit) ||
    pagination.limit < 1 ||
    typeof pagination.offset !== 'number' ||
    !Number.isInteger(pagination.offset) ||
    pagination.offset < 0 ||
    typeof pagination.total !== 'number' ||
    !Number.isInteger(pagination.total) ||
    pagination.total < 0
  ) {
    throw new Error('The server returned invalid revision pagination.');
  }

  return {
    items: value.items.map(parseSummary),
    pagination: {
      limit: pagination.limit,
      offset: pagination.offset,
      total: pagination.total,
    },
  };
}

export async function listRevisionPlans(
  params: RevisionPlanListParams,
  signal?: AbortSignal,
): Promise<RevisionPlanListData> {
  const subjectId = normalizeSubjectId(params);
  const query: Record<string, string | number> = {
    limit: params.limit,
    offset: params.offset,
  };
  if (params.status) query.status = params.status;
  if (subjectId) query.subject_id = subjectId;

  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    plansPath(),
    { query, signal },
  );

  return parseRevisionPlanListData(response.data);
}

export async function getRevisionPlan(
  planId: string,
  signal?: AbortSignal,
): Promise<RevisionPlanDetail> {
  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    planPath(planId),
    { signal },
  );

  return parseRevisionPlanDetail(response.data);
}

export async function generateRevisionPlan(
  input: GenerateRevisionPlanInput = {},
  signal?: AbortSignal,
): Promise<RevisionPlanGeneratedData> {
  const subjectId = normalizeSubjectId(input);
  const lectureId = normalizeLectureId(input);
  const horizonDays = normalizeHorizon(input);
  const body: Record<string, string | number> = {};
  if (subjectId) body.subject_id = subjectId;
  if (lectureId) body.lecture_id = lectureId;
  if (horizonDays !== undefined) body.horizon_days = horizonDays;

  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    generatePath(),
    Object.keys(body).length > 0 ? body : undefined,
    { signal },
  );

  return parseRevisionPlanGeneratedData(response.data);
}

export async function updateRevisionTaskStatus(
  taskId: string,
  status: RevisionTaskStatus,
  signal?: AbortSignal,
): Promise<RevisionTask> {
  const response = await apiClient.patch<ApiSuccessResponse<unknown>>(
    taskPath(taskId),
    { status },
    { signal },
  );

  return parseTask(response.data);
}