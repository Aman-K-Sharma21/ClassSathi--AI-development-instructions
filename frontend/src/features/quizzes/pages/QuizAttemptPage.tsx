import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  Button,
  Card,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { QuestionCard } from '../components/QuestionCard';
import { QuizProgress } from '../components/QuizProgress';
import { quizService } from '../services/quizService';
import type { QuizDetail } from '../types';
import styles from '../quizzes.module.css';

export function QuizAttemptPage() {
  const { quizId } = useParams<{ quizId: string }>();
  const navigate = useNavigate();

  const [quiz, setQuiz] = useState<QuizDetail | null>(null);
  const [attemptId, setAttemptId] = useState<string | null>(null);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [selections, setSelections] = useState<Record<string, string>>({});
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const initAttempt = useCallback(async () => {
    if (!quizId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const [quizData, started] = await Promise.all([
        quizService.getById(quizId),
        quizService.startAttempt(quizId),
      ]);
      setQuiz(quizData);
      setAttemptId(started.id);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to start quiz attempt.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, [quizId]);

  useEffect(() => {
    void initAttempt();
  }, [initAttempt]);

  const handleSubmit = async () => {
    if (!quiz || !attemptId) return;
    setSubmitError(null);
    setIsSubmitting(true);
    try {
      const answers = quiz.questions.map((q) => ({
        question_id: q.id,
        answer: selections[q.id] ?? '',
      }));
      await quizService.submitAttempt(attemptId, answers);
      navigate(`/quiz-attempts/${attemptId}/result`, { replace: true });
    } catch (err) {
      setSubmitError(
        err instanceof ApiError ? err.message : 'Unable to submit quiz answers.',
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) {
    return (
      <Card>
        <LoadingState message="Preparing quiz attempt…" />
      </Card>
    );
  }

  if (loadError || !quiz) {
    return (
      <Card>
        <ErrorState
          title="Could not load quiz"
          message={loadError?.message ?? 'Quiz is unavailable.'}
          requestId={loadError?.requestId}
          onRetry={() => void initAttempt()}
        />
      </Card>
    );
  }

  const question = quiz.questions[currentIndex];
  const answeredCount = Object.keys(selections).length;
  const allAnswered = answeredCount === quiz.questions.length;

  return (
    <div>
      <PageHeader
        title={quiz.title}
        description="Select your answers and submit to receive your backend-calculated score."
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Attempt</span>}
            <Link to="/quizzes" className="cs-btn cs-btn--ghost cs-btn--sm">
              ← Back to quizzes
            </Link>
          </>
        }
      />

      {submitError && (
        <div className="cs-alert cs-alert--error" role="alert" style={{ marginBottom: '1rem' }}>
          {submitError}
        </div>
      )}

      <QuizProgress
        current={currentIndex + 1}
        total={quiz.questions.length}
        answeredCount={answeredCount}
      />

      {question && (
        <QuestionCard
          question={question}
          questionNumber={currentIndex + 1}
          selectedAnswer={selections[question.id]}
          onSelectAnswer={(ans) =>
            setSelections((prev) => ({ ...prev, [question.id]: ans }))
          }
        />
      )}

      <div className={styles.attemptActions}>
        <Button
          variant="secondary"
          disabled={currentIndex === 0}
          onClick={() => setCurrentIndex((i) => Math.max(0, i - 1))}
        >
          ← Previous
        </Button>

        {currentIndex < quiz.questions.length - 1 ? (
          <Button onClick={() => setCurrentIndex((i) => i + 1)}>Next →</Button>
        ) : (
          <Button
            onClick={() => void handleSubmit()}
            isLoading={isSubmitting}
            disabled={!allAnswered}
          >
            Submit answers
          </Button>
        )}
      </div>
    </div>
  );
}
