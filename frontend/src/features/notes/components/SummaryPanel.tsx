import { Card } from '../../../components/shared';
import { env } from '../../../config/env';
import type { LectureNote } from '../types';
import styles from '../notes.module.css';

export interface SummaryPanelProps {
  note: LectureNote;
}

function formatSeconds(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function SummaryPanel({ note }: SummaryPanelProps) {
  return (
    <Card
      title="Summary"
      subtitle={`Generated ${new Date(note.created_at).toLocaleString()}`}
      action={env.useMockData ? <span className="demo-badge">Mock Summary</span> : undefined}
    >
      <p className={styles.summaryText}>{note.summary}</p>

      {note.source_refs.length > 0 && (
        <div className={styles.refsRow} aria-label="Source transcript timestamps">
          {note.source_refs.map((ref, idx) => (
            <span
              key={`${ref.start_seconds}-${ref.end_seconds}-${idx}`}
              className={styles.refChip}
            >
              {formatSeconds(ref.start_seconds)} – {formatSeconds(ref.end_seconds)}
            </span>
          ))}
        </div>
      )}
    </Card>
  );
}
