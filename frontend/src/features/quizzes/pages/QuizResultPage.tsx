import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Card,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { quizService } from '../services/quizService';
import type { QuizAttemptResult } from '../types';
import styles from '../quizzes.module.css';

export function QuizResultPage() {
  const { attemptId } = useParams<{ attemptId: string }>();

  const [result, setResult] = useState<QuizAttemptResult | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const fetchResult = useCallback(async () => {
    if (!attemptId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await quizService.getAttemptResult(attemptId);
      setResult(data);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load quiz result.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, [attemptId]);

  useEffect(() => {
    void fetchResult();
  }, [fetchResult]);

  if (isLoading) {
    return (
      <Card>
        <LoadingState message="Loading quiz result…" />
      </Card>
    );
  }

  if (loadError || !result) {
    return (
      <Card>
        <ErrorState
          title="Could not load quiz result"
          message={loadError?.message ?? 'Result is unavailable.'}
          requestId={loadError?.requestId}
          onRetry={() => void fetchResult()}
        />
      </Card>
    );
  }

  return (
    <div>
      <PageHeader
        title="Quiz Results"
        description="Scores shown here are returned by the server (never calculated in the browser)."
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Result (Demo Only)</span>}
            <Link to="/quizzes" className="cs-btn cs-btn--secondary cs-btn--sm">
              ← Back to quizzes
            </Link>
          </>
        }
      />

      <div className={styles.scoreBanner}>
        <div>
          <div className="cs-stat-label">
            {env.useMockData ? 'Simulated demo score' : 'Server-returned score'}
          </div>
          <div className={styles.scoreBig}>{result.score}%</div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <div style={{ fontWeight: 600, fontSize: '1.125rem' }}>
            {result.correct_count} / {result.question_count} correct
          </div>
          <div className="cs-field__hint">Status: {result.status}</div>
        </div>
      </div>

      {result.answers && result.answers.length > 0 && (
        <Card title="Answer breakdown">
          <div className={styles.optionsList}>
            {result.answers.map((ans, idx) => (
              <div key={`${ans.question_id}-${idx}`} className={styles.answerRow}>
                <div>
                  <div style={{ fontWeight: 600, fontSize: '0.875rem' }}>
                    Question {idx + 1}: {ans.answer}
                  </div>
                  <div className="cs-field__hint">Points: {ans.points_awarded}</div>
                </div>
                <span className={ans.is_correct ? styles.answerCorrect : styles.answerWrong}>
                  {ans.is_correct ? 'Correct' : 'Incorrect'}
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
