import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { quizService } from '../services/quizService';
import type { QuizSummary } from '../types';
import styles from '../quizzes.module.css';

export function QuizzesPage() {
  const [quizzes, setQuizzes] = useState<QuizSummary[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const fetchQuizzes = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await quizService.list({ limit: 20, offset: 0 });
      setQuizzes(data.items);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load quizzes.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchQuizzes();
  }, [fetchQuizzes]);

  return (
    <div>
      <PageHeader
        title="Quizzes"
        description="Practice with multiple-choice quizzes. Official scoring is always calculated by the backend."
        actions={env.useMockData ? <span className="demo-badge">Mock Quizzes</span> : undefined}
      />

      {isLoading ? (
        <Card>
          <LoadingState message="Loading quizzes…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load quizzes"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchQuizzes()}
          />
        </Card>
      ) : quizzes.length === 0 ? (
        <Card>
          <EmptyState
            title="No quizzes available yet"
            message="Generate a quiz from a processed lecture once backend quiz generation is ready."
          />
        </Card>
      ) : (
        <div className={styles.quizGrid}>
          {quizzes.map((quiz) => (
            <Card key={quiz.id} padded={false} className={styles.quizCard}>
              <div>
                <h2 className={styles.quizTitle}>{quiz.title}</h2>
                <div className={styles.quizMeta}>
                  {quiz.question_count} questions · Created{' '}
                  {new Date(quiz.created_at).toLocaleDateString()}
                </div>
              </div>
              <div>
                <Link
                  to={`/quizzes/${quiz.id}/attempt`}
                  className="cs-btn cs-btn--primary cs-btn--sm"
                >
                  Start attempt →
                </Link>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
