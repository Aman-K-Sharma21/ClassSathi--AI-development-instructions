import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Plus,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { PageHeader } from '@/components/shared/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useLecturesQuery } from '@/features/lectures/hooks/useLectures';
import {
  useGenerateRevisionPlanMutation,
  useRevisionPlanQuery,
  useRevisionPlansQuery,
  useUpdateRevisionTaskMutation,
} from '../hooks/useRevision';
import {
  REVISION_DEFAULT_HORIZON,
  REVISION_MAX_HORIZON,
  REVISION_MIN_HORIZON,
  REVISION_PAGE_SIZE,
  REVISION_PLAN_STATUSES,
  REVISION_PLAN_STATUS_LABELS,
  REVISION_TASK_PRIORITY_LABELS,
  REVISION_TASK_STATUSES,
  REVISION_TASK_STATUS_LABELS,
  getRevisionErrorMessage,
  isRevisionTaskOverdue,
  revisionPlanStatusColor,
  revisionProgress,
  revisionProgressFromCounts,
} from '../lib/revision';
import type { RevisionPlanStatus } from '../types';

const SUBJECT_LIMIT = 100;
const LECTURE_LIMIT = 100;

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export function RevisionPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const subjectId = searchParams.get('subjectId') ?? '';
  const statusParam = searchParams.get('status') ?? '';
  const status = REVISION_PLAN_STATUSES.includes(statusParam as RevisionPlanStatus)
    ? (statusParam as RevisionPlanStatus)
    : '';
  const offset = Math.max(0, Number(searchParams.get('offset') ?? '0') || 0);
  const planId = searchParams.get('planId') ?? '';

  const [dialogOpen, setDialogOpen] = useState(false);
  const [generateSubjectId, setGenerateSubjectId] = useState('');
  const [generateLectureId, setGenerateLectureId] = useState('');
  const [horizon, setHorizon] = useState(String(REVISION_DEFAULT_HORIZON));
  const [horizonError, setHorizonError] = useState('');
  const [generateError, setGenerateError] = useState('');
  const [taskError, setTaskError] = useState('');
  const [updatingTaskId, setUpdatingTaskId] = useState('');

  const subjectsQuery = useSubjectsQuery({ limit: SUBJECT_LIMIT, offset: 0 });
  const lecturesQuery = useLecturesQuery(generateSubjectId, {
    limit: LECTURE_LIMIT,
    offset: 0,
  });
  const subjects = subjectsQuery.data?.items ?? [];
  const subjectNameById = new Map(subjects.map((subject) => [subject.id, subject.name]));
  const lectures = lecturesQuery.data?.items ?? [];

  const plansQuery = useRevisionPlansQuery({
    subjectId: subjectId || undefined,
    status: status || undefined,
    limit: REVISION_PAGE_SIZE,
    offset,
  });
  const planDetailQuery = useRevisionPlanQuery(planId, Boolean(planId));
  const generateMutation = useGenerateRevisionPlanMutation();
  const updateTaskMutation = useUpdateRevisionTaskMutation(planId);

  const plans = plansQuery.data?.items ?? [];
  const pagination = plansQuery.data?.pagination;
  const total = pagination?.total ?? 0;
  const limit = pagination?.limit ?? REVISION_PAGE_SIZE;

  useEffect(() => {
    if (generateSubjectId) return;
    setGenerateLectureId('');
  }, [generateSubjectId]);

  function updateParams(patch: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setSearchParams(next, { replace: true });
  }

  function clearFilters() {
    updateParams({ subjectId: null, status: null, offset: null });
  }

  async function handleGenerate() {
    setGenerateError('');
    const parsedHorizon = Number(horizon);
    if (
      !Number.isInteger(parsedHorizon) ||
      parsedHorizon < REVISION_MIN_HORIZON ||
      parsedHorizon > REVISION_MAX_HORIZON
    ) {
      setHorizonError(
        `Horizon must be an integer from ${REVISION_MIN_HORIZON} to ${REVISION_MAX_HORIZON}.`,
      );
      return;
    }
    setHorizonError('');

    try {
      const plan = await generateMutation.mutateAsync({
        subjectId: generateSubjectId || undefined,
        lectureId: generateLectureId || undefined,
        horizonDays: parsedHorizon,
      });
      setDialogOpen(false);
      updateParams({ planId: plan.id, offset: null });
    } catch (error) {
      setGenerateError(getRevisionErrorMessage(error));
    }
  }

  async function handleTaskStatus(taskId: string, nextStatus: 'pending' | 'completed' | 'skipped') {
    if (!planId || updatingTaskId) return;
    setTaskError('');
    setUpdatingTaskId(taskId);
    try {
      await updateTaskMutation.mutateAsync({ taskId, status: nextStatus });
    } catch (error) {
      setTaskError(getRevisionErrorMessage(error));
    } finally {
      setUpdatingTaskId('');
    }
  }

  const selectedPlan = planDetailQuery.data;
  const selectedProgress = selectedPlan ? revisionProgress(selectedPlan.tasks) : null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Revision Planner"
        description="Turn weak topics and due cards into a realistic, day-by-day study plan."
      />

      <Card className="p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="text-xs text-muted-foreground" htmlFor="revision-subject">
                Subject
              </label>
              <select
                id="revision-subject"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={subjectId}
                onChange={(event) =>
                  updateParams({ subjectId: event.target.value || null, offset: null })
                }
              >
                <option value="">All subjects</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-xs text-muted-foreground" htmlFor="revision-status">
                Status
              </label>
              <select
                id="revision-status"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={status}
                onChange={(event) =>
                  updateParams({ status: event.target.value || null, offset: null })
                }
              >
                <option value="">All statuses</option>
                {REVISION_PLAN_STATUSES.map((value) => (
                  <option key={value} value={value}>
                    {REVISION_PLAN_STATUS_LABELS[value]}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={clearFilters}>
              Clear filters
            </Button>
            <Button size="sm" onClick={() => setDialogOpen(true)}>
              <Plus className="mr-2 size-4" />
              Generate plan
            </Button>
          </div>
        </div>
      </Card>

      {plansQuery.isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, index) => (
            <Skeleton key={index} className="h-24 w-full" />
          ))}
        </div>
      ) : plansQuery.isError ? (
        <FormAlert tone="error">
          <p>{getRevisionErrorMessage(plansQuery.error)}</p>
        </FormAlert>
      ) : plans.length === 0 ? (
        <Card className="p-6 text-center">
          <CalendarDays className="mx-auto size-8 text-muted-foreground" />
          <h2 className="mt-3 text-sm font-semibold">No revision plans yet</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Generate a plan from your weak topics and due flashcards.
          </p>
        </Card>
      ) : (
        <>
          <ul className="space-y-3">
            {plans.map((plan) => {
              const progressPercent = revisionProgressFromCounts(
                plan.total_tasks,
                plan.completed_tasks,
              );
              return (
                <li key={plan.id}>
                  <button
                    type="button"
                    onClick={() => updateParams({ planId: plan.id })}
                    className={`w-full rounded-2xl border p-4 text-left transition-colors ${
                      plan.id === planId
                        ? 'border-primary bg-primary/5'
                        : 'border-border bg-card'
                    }`}
                  >
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                      <div className="min-w-0">
                        <h3 className="truncate text-base font-semibold">
                          {plan.title}
                        </h3>
                        <p className="text-xs text-muted-foreground">
                          {subjectNameById.get(plan.subject_id ?? '') ??
                            (plan.subject_id ? 'Subject' : 'All subjects')}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {formatDate(plan.start_date)} – {formatDate(plan.end_date)}
                        </p>
                      </div>
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-medium ${revisionPlanStatusColor(
                          plan.status,
                        )}`}
                      >
                        {REVISION_PLAN_STATUS_LABELS[plan.status]}
                      </span>
                    </div>
                    <div className="mt-3">
                      <div className="h-2 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full bg-primary"
                          style={{ width: `${progressPercent}%` }}
                        />
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {plan.completed_tasks}/{plan.total_tasks} completed
                      </p>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>

          {total > limit ? (
            <nav
              aria-label="Revision plans pagination"
              className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <p className="text-xs tabular-nums text-muted-foreground">
                Showing {Math.min(offset + 1, total)}–
                {Math.min(offset + plans.length, total)} of {total}
              </p>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => updateParams({ offset: String(Math.max(0, offset - limit)) })}
                  disabled={offset === 0 || plansQuery.isFetching}
                >
                  <ChevronLeft className="size-4" />
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => updateParams({ offset: String(offset + limit) })}
                  disabled={offset + limit >= total || plansQuery.isFetching}
                >
                  Next
                  <ChevronRight className="size-4" />
                </Button>
              </div>
            </nav>
          ) : null}
        </>
      )}

      {planId ? (
        <Card className="p-4">
          {planDetailQuery.isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, index) => (
                <Skeleton key={index} className="h-16 w-full" />
              ))}
            </div>
          ) : planDetailQuery.isError ? (
            <FormAlert tone="error">
              <p>{getRevisionErrorMessage(planDetailQuery.error)}</p>
            </FormAlert>
          ) : selectedPlan ? (
            <div className="space-y-4">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <h2 className="text-lg font-semibold">{selectedPlan.title}</h2>
                  <p className="text-xs text-muted-foreground">
                    {subjectNameById.get(selectedPlan.subject_id ?? '') ??
                      (selectedPlan.subject_id ? 'Subject' : 'All subjects')}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {formatDate(selectedPlan.start_date)} – {formatDate(selectedPlan.end_date)}
                    {selectedPlan.target_date
                      ? ` · Target ${formatDate(selectedPlan.target_date)}`
                      : ''}
                  </p>
                </div>
                <span
                  className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-medium ${revisionPlanStatusColor(
                    selectedPlan.status,
                  )}`}
                >
                  {REVISION_PLAN_STATUS_LABELS[selectedPlan.status]}
                </span>
              </div>

              {selectedProgress ? (
                <div>
                  <div className="h-2 overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full bg-primary"
                      style={{ width: `${selectedProgress.percent}%` }}
                    />
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {selectedProgress.completed} completed · {selectedProgress.pending} pending ·{' '}
                    {selectedProgress.skipped} skipped
                  </p>
                </div>
              ) : null}

              {taskError ? (
                <FormAlert tone="error">
                  <p>{taskError}</p>
                </FormAlert>
              ) : null}

              {selectedPlan.tasks.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  This plan has no tasks.
                </p>
              ) : (
                <ul className="space-y-3">
                  {selectedPlan.tasks.map((task) => {
                    const overdue = isRevisionTaskOverdue(task, todayIso());
                    return (
                      <li
                        key={task.id}
                        className="rounded-2xl border border-border/70 bg-card p-4"
                      >
                        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                          <div className="min-w-0">
                            <h3 className="text-sm font-semibold">{task.title}</h3>
                            <p className="mt-1 text-xs text-muted-foreground">
                              {REVISION_TASK_PRIORITY_LABELS[task.priority]} ·{' '}
                              {task.task_type.replace(/_/g, ' ')}
                            </p>
                            <p className="mt-1 text-sm text-muted-foreground">
                              {task.description}
                            </p>
                            <p className="mt-2 text-xs text-muted-foreground">
                              Due {formatDate(task.scheduled_for)}
                              {overdue ? ' · Overdue' : ''}
                              {task.lecture_title ? ` · ${task.lecture_title}` : ''}
                            </p>
                          </div>
                          <span className="inline-flex rounded-full border border-border bg-muted px-2.5 py-1 text-xs font-medium">
                            {REVISION_TASK_STATUS_LABELS[task.status]}
                          </span>
                        </div>

                        <div className="mt-3 flex flex-wrap gap-2">
                          {REVISION_TASK_STATUSES.map((nextStatus) => (
                            <Button
                              key={nextStatus}
                              size="sm"
                              variant={task.status === nextStatus ? 'secondary' : 'outline'}
                              disabled={
                                task.status === nextStatus ||
                                updatingTaskId === task.id
                              }
                              onClick={() =>
                                void handleTaskStatus(task.id, nextStatus)
                              }
                            >
                              {updatingTaskId === task.id &&
                              task.status !== nextStatus
                                ? 'Saving…'
                                : REVISION_TASK_STATUS_LABELS[nextStatus]}
                            </Button>
                          ))}
                        </div>

                        <div className="mt-3 flex flex-wrap gap-2">
                          {task.lecture_id ? (
                            <Link
                              to={`/lectures/${task.lecture_id}`}
                              className="text-xs font-medium text-primary underline"
                            >
                              Open lecture
                            </Link>
                          ) : null}
                          {selectedPlan.subject_id ? (
                            <Link
                              to={`/subjects/${selectedPlan.subject_id}/lectures`}
                              className="text-xs font-medium text-primary underline"
                            >
                              Open subject
                            </Link>
                          ) : null}
                          <Link
                            to="/learning-gaps"
                            className="text-xs font-medium text-primary underline"
                          >
                            Learning gaps
                          </Link>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              <div className="flex flex-wrap gap-2">
                {selectedPlan.subject_id ? (
                  <Link
                    to={`/subjects/${selectedPlan.subject_id}/lectures`}
                    className="text-xs font-medium text-primary underline"
                  >
                    Open subject workspace
                  </Link>
                ) : null}
              </div>
            </div>
          ) : null}
        </Card>
      ) : null}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Generate revision plan</DialogTitle>
            <DialogDescription>
              Create a plan from weak topics and due flashcards. Generation runs on the server.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3">
            <div>
              <label className="text-xs text-muted-foreground" htmlFor="generate-subject">
                Subject (optional)
              </label>
              <select
                id="generate-subject"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={generateSubjectId}
                onChange={(event) => setGenerateSubjectId(event.target.value)}
              >
                <option value="">All subjects</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-xs text-muted-foreground" htmlFor="generate-lecture">
                Lecture (optional)
              </label>
              <select
                id="generate-lecture"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={generateLectureId}
                onChange={(event) => setGenerateLectureId(event.target.value)}
                disabled={!generateSubjectId}
              >
                <option value="">All lectures</option>
                {lectures.map((lecture) => (
                  <option key={lecture.id} value={lecture.id}>
                    {lecture.title}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-xs text-muted-foreground" htmlFor="generate-horizon">
                Horizon (days)
              </label>
              <input
                id="generate-horizon"
                type="number"
                min={REVISION_MIN_HORIZON}
                max={REVISION_MAX_HORIZON}
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={horizon}
                onChange={(event) => setHorizon(event.target.value)}
              />
              {horizonError ? (
                <p className="mt-1 text-xs text-destructive">{horizonError}</p>
              ) : null}
            </div>
          </div>

          {generateError ? (
            <FormAlert tone="error">
              <p>{generateError}</p>
            </FormAlert>
          ) : null}

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setDialogOpen(false)}
              disabled={generateMutation.isPending}
            >
              Cancel
            </Button>
            <Button onClick={() => void handleGenerate()} disabled={generateMutation.isPending}>
              {generateMutation.isPending ? (
                <>
                  <Loader2 className="mr-2 size-4 animate-spin" />
                  Generating…
                </>
              ) : (
                'Generate plan'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function formatDate(value: string): string {
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString();
}