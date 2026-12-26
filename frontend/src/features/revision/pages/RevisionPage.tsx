import { useCallback, useEffect, useState } from 'react';
import {
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { RevisionTask } from '../components/RevisionTask';
import { revisionService } from '../services/revisionService';
import type {
  RevisionPlanDetail,
  RevisionTaskItem,
  RevisionTaskStatus,
} from '../types';
import styles from '../revision.module.css';

export function RevisionPage() {
  const [plan, setPlan] = useState<RevisionPlanDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [updatingTaskId, setUpdatingTaskId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const fetchPlan = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const list = await revisionService.listPlans({ limit: 10, offset: 0 });
      if (list.items.length === 0) {
        setPlan(null);
      } else {
        const detail = await revisionService.getPlan(list.items[0].id);
        setPlan(detail);
      }
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load revision plans.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchPlan();
  }, [fetchPlan]);

  const handleUpdateTaskStatus = async (
    task: RevisionTaskItem,
    status: RevisionTaskStatus,
  ) => {
    setUpdatingTaskId(task.id);
    setActionError(null);
    try {
      const updated = await revisionService.updateTask(task.id, { status });
      setPlan((prev) =>
        prev
          ? {
              ...prev,
              tasks: prev.tasks.map((t) => (t.id === updated.id ? updated : t)),
            }
          : prev,
      );
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : 'Unable to update task status.',
      );
    } finally {
      setUpdatingTaskId(null);
    }
  };

  return (
    <div>
      <PageHeader
        title="Revision Planner"
        description="Scheduled study tasks and due dates returned by the backend revision planner."
        actions={env.useMockData ? <span className="demo-badge">Mock Plan</span> : undefined}
      />

      {actionError && (
        <div className="cs-alert cs-alert--error" role="alert" style={{ marginBottom: '1rem' }}>
          {actionError}
        </div>
      )}

      {isLoading ? (
        <Card>
          <LoadingState message="Loading revision plan…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load revision planner"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchPlan()}
          />
        </Card>
      ) : !plan ? (
        <Card>
          <EmptyState
            title="No active revision plan"
            message="Revision plans will appear here once generated from your weak topics and study availability."
          />
        </Card>
      ) : (
        <Card
          title={plan.title}
          subtitle={`${plan.start_date} to ${plan.end_date} · Status: ${plan.status}`}
        >
          {plan.tasks.length === 0 ? (
            <EmptyState
              title="No tasks scheduled"
              message="This revision plan currently has no tasks."
            />
          ) : (
            <div className={styles.tasksList}>
              {plan.tasks.map((task) => (
                <RevisionTask
                  key={task.id}
                  task={task}
                  isUpdating={updatingTaskId === task.id}
                  onUpdateStatus={(t, status) => void handleUpdateTaskStatus(t, status)}
                />
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
