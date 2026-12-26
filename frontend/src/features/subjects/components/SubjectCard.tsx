import { Link } from 'react-router-dom';
import { Button, Card } from '../../../components/shared';
import type { Subject } from '../types';
import styles from '../subjects.module.css';

export interface SubjectCardProps {
  subject: Subject;
  onEdit: (subject: Subject) => void;
  onDelete: (subject: Subject) => void;
  isDeleting?: boolean;
}

function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function SubjectCard({
  subject,
  onEdit,
  onDelete,
  isDeleting = false,
}: SubjectCardProps) {
  const accentColor = subject.color || 'var(--color-primary)';

  return (
    <Card padded={false} className={styles.subjectCard}>
      <div>
        <div className={styles.accentBar} style={{ backgroundColor: accentColor }} />
        <div className={styles.cardBody}>
          <div className={styles.cardTop}>
            <div className={styles.subjectTitleRow}>
              <span
                className={styles.colorDot}
                style={{ backgroundColor: accentColor }}
                aria-hidden="true"
              />
              <h3 className={styles.subjectName}>{subject.name}</h3>
            </div>
          </div>

          <p
            className={[
              styles.subjectDesc,
              !subject.description ? styles.subjectDescEmpty : '',
            ]
              .filter(Boolean)
              .join(' ')}
          >
            {subject.description || 'No description added yet.'}
          </p>

          <div className={styles.cardMeta}>
            Updated {formatDate(subject.updated_at)}
          </div>
        </div>
      </div>

      <div className={styles.cardFooter}>
        <Link
          to={`/subjects/${subject.id}/lectures`}
          className="cs-btn cs-btn--primary cs-btn--sm"
        >
          Open lectures →
        </Link>

        <div className={styles.cardActions}>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onEdit(subject)}
            aria-label={`Edit ${subject.name}`}
          >
            Edit
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onDelete(subject)}
            isLoading={isDeleting}
            aria-label={`Delete ${subject.name}`}
          >
            Delete
          </Button>
        </div>
      </div>
    </Card>
  );
}
