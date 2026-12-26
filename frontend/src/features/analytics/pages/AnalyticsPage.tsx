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
import { MetricCard } from '../components/MetricCard';
import { ProgressChart } from '../components/ProgressChart';
import { analyticsService } from '../services/analyticsService';
import type { AnalyticsOverview, TopicMasteryItem } from '../types';
import styles from '../analytics.module.css';

export function AnalyticsPage() {
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [topics, setTopics] = useState<TopicMasteryItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const fetchAnalytics = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const [ov, tp] = await Promise.all([
        analyticsService.getOverview(),
        analyticsService.listTopics(false),
      ]);
      setOverview(ov);
      setTopics(tp.items);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load analytics.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchAnalytics();
  }, [fetchAnalytics]);

  return (
    <div>
      <PageHeader
        title="Analytics"
        description="Learning progress and usage metrics returned from GET /api/v1/analytics/overview."
        actions={env.useMockData ? <span className="demo-badge">Mock Analytics</span> : undefined}
      />

      {isLoading ? (
        <Card>
          <LoadingState message="Loading analytics…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load analytics"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchAnalytics()}
          />
        </Card>
      ) : !overview ? (
        <Card>
          <EmptyState
            title="No analytics data available"
            message="Start uploading lectures, taking quizzes, and reviewing flashcards to build your progress report."
          />
        </Card>
      ) : (
        <>
          <section className={styles.metricsGrid} aria-label="Learning overview metrics">
            <MetricCard
              label="Subjects"
              value={overview.subjects_count}
              note={`${overview.ready_lectures_count} / ${overview.lectures_count} lectures ready`}
            />
            <MetricCard
              label="Average quiz score"
              value={`${overview.average_quiz_score}%`}
              note={`${overview.quiz_attempts} quiz attempts`}
            />
            <MetricCard
              label="Flashcard reviews"
              value={overview.flashcard_reviews}
              note={`${overview.due_flashcards} due now`}
            />
            <MetricCard
              label="Weak topics"
              value={overview.weak_topics_count}
              note="Rule-based signals"
            />
          </section>

          <div className={styles.chartGrid}>
            <ProgressChart topics={topics} />

            <Card
              title="AI & transcription usage"
              subtitle="Minimized usage accounting returned by the backend"
            >
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>Input tokens</span>
                <span className={styles.usageValue}>
                  {overview.ai_usage.input_tokens.toLocaleString()}
                </span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>Output tokens</span>
                <span className={styles.usageValue}>
                  {overview.ai_usage.output_tokens.toLocaleString()}
                </span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>Remaining token quota</span>
                <span className={styles.usageValue}>
                  {overview.ai_usage.quota_remaining_tokens.toLocaleString()}
                </span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>Transcription seconds</span>
                <span className={styles.usageValue}>
                  {overview.ai_usage.transcription_seconds}s
                </span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>Remaining audio quota</span>
                <span className={styles.usageValue}>
                  {overview.ai_usage.quota_remaining_transcription_seconds}s
                </span>
              </div>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
