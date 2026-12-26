import { Link } from 'react-router-dom';
import type { ChatCitation } from '../types';
import styles from '../tutor.module.css';

export interface SourceReferenceListProps {
  citations?: ChatCitation[];
}

function formatSeconds(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

/**
 * Renders citation links ONLY when returned by the documented API.
 */
export function SourceReferenceList({ citations }: SourceReferenceListProps) {
  if (!citations || citations.length === 0) {
    return null;
  }

  return (
    <div className={styles.citationsWrap} aria-label="Source references">
      {citations.map((cite, idx) => (
        <Link
          key={`${cite.lecture_id}-${cite.start_seconds}-${idx}`}
          to={`/lectures/${cite.lecture_id}`}
          className={styles.citationChip}
          title="Open referenced lecture"
        >
          Source {idx + 1} · {formatSeconds(cite.start_seconds)}–{formatSeconds(cite.end_seconds)}
        </Link>
      ))}
    </div>
  );
}
