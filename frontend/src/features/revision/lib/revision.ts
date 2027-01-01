import { isApiError } from '@/lib/errors';

export const REVISION_PAGE_SIZE = 20;
export const REVISION_MIN_HORIZON = 1;
export const REVISION_MAX_HORIZON = 30;
export const REVISION_DEFAULT_HORIZON = 7;

export const REVISION_PLAN_STATUSES = [
  'active',
  'completed',
  'archived',
] as const;

export const REVISION_TASK_STATUSES = [
  'pending',
  'completed',
  'skipped',
] as const;

export const REVISION_PLAN_STATUS_LABELS: Record<string, string> = {
  active: 'Active',
  completed: 'Completed',
  archived: 'Archived',
};

export const REVISION_TASK_STATUS_LABELS: Record<string, string> = {
  pending: 'Pending',
  completed: 'Completed',
  skipped: 'Skipped',
};

export const REVISION_TASK_PRIORITY_LABELS: Record<string, string> = {
  high: 'High priority',
  normal: 'Normal priority',
};

export function revisionPlanStatusColor(status: string): string {
  if (status === 'active') {
    return 'border-primary/30 bg-primary/10 text-primary';
  }
  if (status === 'completed') {
    return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
  }
  return 'border-border bg-muted text-muted-foreground';
}

export function getRevisionErrorMessage(error: unknown): string {
  if (!isApiError(error)) {
    return 'The revision request failed. Please try again.';
  }
  if (error.status === 401) return 'Sign in again to use the revision planner.';
  if (error.status === 403) return 'You do not have permission to access this revision plan.';
  if (error.status === 404) return 'The requested revision plan or task was not found.';
  if (error.status === 409) return 'This revision task was updated elsewhere. Refresh and try again.';
  if (error.status === 422) return 'The revision request was invalid. Check the selected values.';
  if (error.status === 429) return 'Too many requests. Wait a moment and try again.';
  if (error.status === 0) return 'Could not connect to the ClassSathi API. Check your connection.';
  if (error.status >= 500) return 'The revision service failed. Please try again.';
  return error.message || 'The revision request failed.';
}

export function revisionProgress(tasks: { status: string }[]): {
  total: number;
  completed: number;
  pending: number;
  skipped: number;
  percent: number;
} {
  const total = tasks.length;
  const completed = tasks.filter((task) => task.status === 'completed').length;
  const pending = tasks.filter((task) => task.status === 'pending').length;
  const skipped = tasks.filter((task) => task.status === 'skipped').length;
  const percent = total > 0 ? Math.round((completed / total) * 100) : 0;

  return { total, completed, pending, skipped, percent };
}

export function revisionProgressFromCounts(
  total: number,
  completed: number,
): number {
  return total > 0 ? Math.round((completed / total) * 100) : 0;
}

export function isRevisionTaskOverdue(
  task: { scheduled_for: string; status: string },
  today: string,
): boolean {
  return task.status === 'pending' && task.scheduled_for < today;
}

export function formatRevisionDate(value: string): string {
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString();
}