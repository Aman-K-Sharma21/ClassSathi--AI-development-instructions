import { Button } from '../../../components/shared';
import type { RevisionTaskItem, RevisionTaskStatus } from '../types';
import styles from '../revision.module.css';

export interface RevisionTaskProps {
  task: RevisionTaskItem;
  isUpdating?: boolean;
  onUpdateStatus: (task: RevisionTaskItem, status: RevisionTaskStatus) => void;
}

function getBadgeClass(status: RevisionTaskStatus): string {
  switch (status) {
    case 'completed':
      return styles.badgeCompleted;
    case 'skipped':
      return styles.badgeSkipped;
    default:
      return styles.badgePending;
  }
}

export function RevisionTask({
  task,
  isUpdating = false,
  onUpdateStatus,
}: RevisionTaskProps) {
  const isDone = task.status === 'completed';

  return (
    <div
      className={[styles.taskRow, isDone ? styles.taskCompleted : '']
        .filter(Boolean)
        .join(' ')}
    >
      <div className={styles.taskInfo}>
        <h3
          className={[styles.taskTitle, isDone ? styles.taskTitleDone : '']
            .filter(Boolean)
            .join(' ')}
        >
          {task.title}
        </h3>
        <div className={styles.taskMeta}>
          <span>Scheduled: {task.scheduled_for}</span>
          <span>Type: {task.task_type}</span>
          <span className={`${styles.statusBadge} ${getBadgeClass(task.status)}`}>
            {task.status}
          </span>
        </div>
      </div>

      <div className={styles.taskActions}>
        {task.status !== 'completed' ? (
          <Button
            size="sm"
            isLoading={isUpdating}
            onClick={() => onUpdateStatus(task, 'completed')}
          >
            Mark complete
          </Button>
        ) : (
          <Button
            variant="secondary"
            size="sm"
            isLoading={isUpdating}
            onClick={() => onUpdateStatus(task, 'pending')}
          >
            Reopen
          </Button>
        )}
        {task.status === 'pending' && (
          <Button
            variant="ghost"
            size="sm"
            disabled={isUpdating}
            onClick={() => onUpdateStatus(task, 'skipped')}
          >
            Skip
          </Button>
        )}
      </div>
    </div>
  );
}
