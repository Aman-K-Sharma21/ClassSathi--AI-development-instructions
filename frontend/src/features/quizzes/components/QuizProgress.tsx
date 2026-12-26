import styles from '../quizzes.module.css';

export interface QuizProgressProps {
  current: number;
  total: number;
  answeredCount: number;
}

export function QuizProgress({ current, total, answeredCount }: QuizProgressProps) {
  const pct = total > 0 ? Math.round((answeredCount / total) * 100) : 0;

  return (
    <div style={{ marginBottom: '1.25rem' }}>
      <div className={styles.progressHeader}>
        <span>
          Question {current} of {total}
        </span>
        <span>
          {answeredCount} / {total} answered ({pct}%)
        </span>
      </div>
      <div
        className={styles.progressTrack}
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div className={styles.progressFill} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
