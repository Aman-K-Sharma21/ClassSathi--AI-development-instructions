import { Card, EmptyState } from '../../../components/shared';
import type { LectureNote } from '../types';
import { SummaryPanel } from './SummaryPanel';
import styles from '../notes.module.css';

export interface NoteViewerProps {
  note: LectureNote;
}

export function NoteViewer({ note }: NoteViewerProps) {
  return (
    <div className={styles.notesLayout}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
        <SummaryPanel note={note} />

        <Card
          title="Key points"
          subtitle={`${note.key_points.length} takeaways from this lecture`}
        >
          {note.key_points.length === 0 ? (
            <EmptyState
              title="No key points included"
              message="This notes version did not return key points."
            />
          ) : (
            <ul className={styles.keyPointsList}>
              {note.key_points.map((point, index) => (
                <li key={index} className={styles.keyPointItem}>
                  <span className={styles.pointBullet} aria-hidden="true">
                    {index + 1}
                  </span>
                  <span>{point}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card
        title="Key definitions"
        subtitle="Terms and concepts extracted for review"
      >
        {note.definitions.length === 0 ? (
          <EmptyState
            title="No definitions included"
            message="Regenerate notes with definitions enabled to include glossary terms."
          />
        ) : (
          <div className={styles.definitionsList}>
            {note.definitions.map((item, index) => (
              <div key={`${item.term}-${index}`} className={styles.definitionItem}>
                <h3 className={styles.term}>{item.term}</h3>
                <p className={styles.definitionText}>{item.definition}</p>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
