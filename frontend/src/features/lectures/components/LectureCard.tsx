import { Link } from 'react-router-dom';
import { Button, Card } from '../../../components/shared';
import type { Lecture, ProcessingStatusValue } from '../types';
import styles from '../lectures.module.css';

export const STATUS_LABELS: Record<ProcessingStatusValue, string> = {
  awaiting_upload: 'Awaiting upload',
  queued: 'Queued',
  transcribing: 'Transcribing',
  generating_notes: 'Generating notes',
  indexing: 'Indexing',
  ready: 'Ready',
  failed: 'Failed',
};

export function getStatusClass(status: ProcessingStatusValue): string {
  switch (status) {
    case 'ready':
      return styles.statusReady;
    case 'failed':
      return styles.statusFailed;
    case 'awaiting_upload':
      return styles.statusAwaiting;
    default:
      return styles.statusActive;
  }
}

export interface LectureCardProps {
  lecture: Lecture;
  onDelete?: (lecture: Lecture) => void;
  isDeleting?: boolean;
}

function formatDate(iso: string | null): string {
  if (!iso) return 'Not set';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function LectureCard({
  lecture,
  onDelete,
  isDeleting = false,
}: LectureCardProps) {
  return (
    <Card padded={false} className={styles.lectureCard}>
      <div className={styles.lectureMain}>
        <div className={styles.lectureTitleRow}>
          <h3 className={styles.lectureTitle}>{lecture.title}</h3>
          <span className={`${styles.statusPill} ${getStatusClass(lecture.processing_status)}`}>
            <span className={styles.statusDot} aria-hidden="true" />
            {STATUS_LABELS[lecture.processing_status]}
          </span>
        </div>

        {lecture.description && (
          <p className={styles.lectureDesc}>{lecture.description}</p>
        )}

        <div className={styles.lectureMeta}>
          <span>Recorded: {formatDate(lecture.recorded_at)}</span>
          <span>Updated: {formatDate(lecture.updated_at)}</span>
        </div>
      </div>

      <div className={styles.lectureActions}>
        <Link
          to={`/lectures/${lecture.id}`}
          className="cs-btn cs-btn--primary cs-btn--sm"
        >
          Open lecture
        </Link>
        {lecture.processing_status === 'ready' && (
          <Link
            to={`/lectures/${lecture.id}/notes`}
            className="cs-btn cs-btn--secondary cs-btn--sm"
          >
            View notes
          </Link>
        )}
        {onDelete && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onDelete(lecture)}
            isLoading={isDeleting}
            aria-label={`Delete ${lecture.title}`}
          >
            Delete
          </Button>
        )}
      </div>
    </Card>
  );
}
