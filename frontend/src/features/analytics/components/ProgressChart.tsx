import { Card, EmptyState } from '../../../components/shared';
import type { TopicMasteryItem } from '../types';
import styles from '../analytics.module.css';

export interface ProgressChartProps {
  topics: TopicMasteryItem[];
}

function formatTopicLabel(key: string): string {
  return key.replace(/_/g, ' ');
}

export function ProgressChart({ topics }: ProgressChartProps) {
  return (
    <Card
      title="Topic mastery"
      subtitle="Rule-based mastery scores from GET /api/v1/learning/topics"
    >
      {topics.length === 0 ? (
        <EmptyState
          title="No topic data yet"
          message="Complete quizzes and flashcard reviews to see server-calculated mastery signals."
        />
      ) : (
        <div className={styles.barList}>
          {topics.map((topic) => {
            const pct = Math.max(0, Math.min(100, Math.round(topic.mastery_score * 100)));
            const isWeak = Boolean(topic.weak_reason);
            return (
              <div key={topic.topic_key} className={styles.barItem}>
                <div className={styles.barHeader}>
                  <span className={styles.barLabel}>
                    {formatTopicLabel(topic.topic_key)}
                    {isWeak ? ' (Needs review)' : ''}
                  </span>
                  <span className={styles.barValue}>
                    {pct}% · {topic.evidence_count} evidence
                  </span>
                </div>
                <div
                  className={styles.barTrack}
                  role="progressbar"
                  aria-label={`${formatTopicLabel(topic.topic_key)} mastery`}
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <div
                    className={[styles.barFill, isWeak ? styles.barFillWeak : '']
                      .filter(Boolean)
                      .join(' ')}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
