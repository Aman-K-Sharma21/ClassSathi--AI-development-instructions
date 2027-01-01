import { useEffect, useRef, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { PageHeader } from '@/components/shared/PageHeader';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useQuizDetailQuery } from '../hooks/useQuizzes';
import { useQuizAttemptQuery } from '../hooks/useQuizzes';
import { useSubmitQuizAttemptMutation } from '../hooks/useQuizzes';
import { getQuizDetailError, getQuizAttemptError, getQuizSubmissionError } from '../lib/quizzes';
import { formatDateTime } from '@/lib/formatters';

function draftStorageKey(attemptId: string): string {
  return `classsathi:quiz-attempt:${attemptId}:answers`;
}

function readDraftAnswers(attemptId: string): Record<string, string> {
  if (typeof window === 'undefined' || !attemptId) {
    return {};
  }

  try {
    const raw = window.sessionStorage.getItem(draftStorageKey(attemptId));
    if (!raw) {
      return {};
    }
    const parsed = JSON.parse(raw) as unknown;
    if (typeof parsed !== 'object' || parsed === null) {
      return {};
    }
    const result: Record<string, string> = {};
    for (const [key, value] of Object.entries(parsed)) {
      if (typeof value === 'string') {
        result[key] = value;
      }
    }
    return result;
  } catch {
    return {};
  }
}

function writeDraftAnswers(
  attemptId: string,
  answers: Record<string, string>,
): void {
  if (typeof window === 'undefined' || !attemptId) {
    return;
  }

  try {
    window.sessionStorage.setItem(
      draftStorageKey(attemptId),
      JSON.stringify(answers),
    );
  } catch {
    // Ignore storage failures; in-memory state still works.
  }
}

function clearDraftAnswers(attemptId: string): void {
  if (typeof window === 'undefined' || !attemptId) {
    return;
  }

  try {
    window.sessionStorage.removeItem(draftStorageKey(attemptId));
  } catch {
    // Ignore storage failures.
  }
}

export function QuizAttemptPage() {
  const { quizId = '', attemptId = '' } = useParams<{
    quizId: string;
    attemptId: string;
  }>();

  const quizQuery = useQuizDetailQuery(quizId);
  const attemptQuery = useQuizAttemptQuery(attemptId);
  const submitMutation = useSubmitQuizAttemptMutation();

  const [currentIndex, setCurrentIndex] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string>>(() =>
    readDraftAnswers(attemptId),
  );
  const [showIncompleteWarning, setShowIncompleteWarning] = useState(false);
  const submittedRef = useRef(false);

  useEffect(() => {
    if (!attemptQuery.data) return;
    const backendAnswers: Record<string, string> = {};
    for (const answer of attemptQuery.data.answers) {
      backendAnswers[answer.question_id] = answer.answer;
    }

    if (attemptQuery.data.status === 'submitted') {
      setAnswers(backendAnswers);
      clearDraftAnswers(attemptId);
      return;
    }

    setAnswers((current) => ({ ...backendAnswers, ...current }));
  }, [attemptQuery.data, attemptId]);

  useEffect(() => {
    if (!attemptQuery.data || attemptQuery.data.status === 'submitted') {
      return;
    }
    writeDraftAnswers(attemptId, answers);
  }, [answers, attemptId, attemptQuery.data]);

  if (!quizId || !attemptId) {
    return <div className="p-6">Quiz attempt not found.</div>;
  }

  if (quizQuery.isPending || attemptQuery.isPending) {
    return (
      <div role="status" aria-label="Loading quiz attempt" className="space-y-3">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-40 rounded-2xl" />
      </div>
    );
  }

  if (quizQuery.isError) {
    return (
      <FormAlert tone="error">
        <p>{getQuizDetailError(quizQuery.error).message}</p>
      </FormAlert>
    );
  }

  if (attemptQuery.isError) {
    return (
      <FormAlert tone="error">
        <p>{getQuizAttemptError(attemptQuery.error).message}</p>
      </FormAlert>
    );
  }

  const quiz = quizQuery.data;
  const attempt = attemptQuery.data;
  const isSubmitted = attempt.status === 'submitted';
  const currentQuestion = quiz.questions[currentIndex];
  const answeredCount = Object.keys(answers).length;
  const totalQuestions = quiz.questions.length;

  function selectAnswer(questionId: string, option: string) {
    if (isSubmitted) return;
    setAnswers((current) => ({ ...current, [questionId]: option }));
  }

  function submitAttempt() {
    if (submittedRef.current || submitMutation.isPending || isSubmitted) {
      return;
    }

    const firstUnansweredIndex = quiz.questions.findIndex(
      (question) => !answers[question.id],
    );
    if (firstUnansweredIndex >= 0) {
      setShowIncompleteWarning(true);
      setCurrentIndex(firstUnansweredIndex);
      return;
    }

    submittedRef.current = true;
    submitMutation.mutate(
      {
        attemptId,
        input: {
          answers: quiz.questions.map((question) => ({
            question_id: question.id,
            answer: answers[question.id],
          })),
        },
      },
      {
        onSuccess: () => {
          clearDraftAnswers(attemptId);
        },
        onError: () => {
          submittedRef.current = false;
        },
      },
    );
  }

  return (
    <div className="animate-rise-in space-y-6">
      <PageHeader
        eyebrow="Quiz attempt"
        title={quiz.title}
        description={
          isSubmitted
            ? 'Review your submitted answers and explanations.'
            : `Question ${currentIndex + 1} of ${totalQuestions}`
        }
      />

      {!isSubmitted ? (
        <Card>
          <CardContent className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm font-medium text-foreground">
                {answeredCount} of {totalQuestions} answered
              </p>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setCurrentIndex(Math.max(0, currentIndex - 1))}
                disabled={currentIndex === 0}
              >
                Previous
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  setCurrentIndex(
                    Math.min(totalQuestions - 1, currentIndex + 1),
                  )
                }
                disabled={currentIndex === totalQuestions - 1}
              >
                Next
              </Button>
            </div>

            <nav
              aria-label="Question navigation"
              className="mt-4 flex flex-wrap gap-2"
            >
              {quiz.questions.map((question, index) => (
                <button
                  key={question.id}
                  type="button"
                  onClick={() => setCurrentIndex(index)}
                  className={`flex size-9 items-center justify-center rounded-lg border text-xs font-medium transition-colors ${
                    index === currentIndex
                      ? 'border-primary bg-primary text-primary-foreground'
                      : answers[question.id]
                        ? 'border-secondary bg-secondary/20 text-secondary-foreground'
                        : 'border-border bg-card text-muted-foreground'
                  }`}
                  aria-current={index === currentIndex ? 'true' : undefined}
                >
                  {index + 1}
                </button>
              ))}
            </nav>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardContent className="p-5">
          {currentQuestion ? (
            <>
              <h2 className="text-base font-semibold text-foreground">
                {currentQuestion.prompt}
              </h2>
              {currentQuestion.options ? (
                <fieldset className="mt-4 space-y-2" disabled={isSubmitted}>
                  <legend className="sr-only">Answer options</legend>
                  {currentQuestion.options.map((option) => (
                    <label
                      key={option}
                      className={`flex cursor-pointer items-start gap-3 rounded-xl border px-3.5 py-3 transition-colors ${
                        answers[currentQuestion.id] === option
                          ? 'border-primary bg-primary/5'
                          : 'border-border/70 bg-card hover:bg-card/80'
                      }`}
                    >
                      <input
                        type="radio"
                        name={currentQuestion.id}
                        value={option}
                        checked={answers[currentQuestion.id] === option}
                        onChange={() => selectAnswer(currentQuestion.id, option)}
                        disabled={isSubmitted}
                        className="mt-1 size-4 accent-primary"
                      />
                      <span className="min-w-0 text-sm leading-6 text-foreground">
                        {option}
                      </span>
                    </label>
                  ))}
                </fieldset>
              ) : (
                <p className="mt-3 text-sm text-muted-foreground">
                  No answer options were returned for this question.
                </p>
              )}

              {isSubmitted ? (
                <div className="mt-4 rounded-xl border border-border/70 bg-muted/20 p-4">
                  <p className="text-sm font-medium text-foreground">
                    Your answer:{' '}
                    {answers[currentQuestion.id] || 'Not answered'}
                  </p>
                  {attempt.answers.find(
                    (answer) => answer.question_id === currentQuestion.id,
                  )?.is_correct !== null ? (
                    <p className="mt-1 text-sm text-muted-foreground">
                      {attempt.answers.find(
                        (answer) => answer.question_id === currentQuestion.id,
                      )?.is_correct
                        ? 'Correct'
                        : 'Incorrect'}
                    </p>
                  ) : null}
                  {attempt.answers.find(
                    (answer) => answer.question_id === currentQuestion.id,
                  )?.explanation ? (
                    <p className="mt-2 text-sm leading-6 text-muted-foreground">
                      {
                        attempt.answers.find(
                          (answer) => answer.question_id === currentQuestion.id,
                        )?.explanation
                      }
                    </p>
                  ) : null}
                </div>
              ) : null}
            </>
          ) : (
            <p className="text-sm text-muted-foreground">
              No question is available.
            </p>
          )}
        </CardContent>
      </Card>

      {!isSubmitted ? (
        <Card>
          <CardContent className="p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-muted-foreground">
                Submit when you are ready. The backend scores the attempt.
              </p>
              <Button
                type="button"
                onClick={submitAttempt}
                disabled={submitMutation.isPending}
              >
                {submitMutation.isPending ? 'Submitting…' : 'Submit quiz'}
              </Button>
            </div>
            {showIncompleteWarning ? (
              <div className="mt-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                <p>
                  {quiz.questions.filter((question) => !answers[question.id])
                    .length}{' '}
                  question(s) are unanswered. Answer them before submitting.
                </p>
                <div className="mt-2 flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setShowIncompleteWarning(false)}
                  >
                    Keep answering
                  </Button>
                </div>
              </div>
            ) : null}
            {submitMutation.isError ? (
              <p className="mt-3 text-sm text-red-600">
                {getQuizSubmissionError(submitMutation.error).message}
              </p>
            ) : null}
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="p-5 space-y-4">
            <h2 className="text-base font-semibold text-foreground">
              Result
            </h2>
            <dl className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-border/70 p-3">
                <dt className="text-xs text-muted-foreground">Score</dt>
                <dd className="mt-1 text-lg font-semibold text-foreground">
                  {attempt.score ?? '—'}
                </dd>
              </div>
              <div className="rounded-xl border border-border/70 p-3">
                <dt className="text-xs text-muted-foreground">Correct</dt>
                <dd className="mt-1 text-lg font-semibold text-foreground">
                  {attempt.correct_count ?? '—'} /{' '}
                  {attempt.question_count ?? totalQuestions}
                </dd>
              </div>
              <div className="rounded-xl border border-border/70 p-3">
                <dt className="text-xs text-muted-foreground">Submitted</dt>
                <dd className="mt-1 text-sm font-medium text-foreground">
                  {attempt.submitted_at
                    ? formatDateTime(attempt.submitted_at)
                    : '—'}
                </dd>
              </div>
            </dl>
            <div className="flex flex-wrap gap-3">
              <Button asChild variant="outline">
                <Link to={`/quizzes/${quizId}`}>Back to quiz</Link>
              </Button>
              <Button asChild variant="outline">
                <Link to="/quizzes">Quiz library</Link>
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}