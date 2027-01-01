import { useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import { PageHeader } from '@/components/shared/PageHeader';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useQuizDetailQuery } from '../hooks/useQuizzes';
import { useStartQuizAttemptMutation } from '../hooks/useQuizzes';
import { useQuizAttemptsQuery } from '../hooks/useQuizzes';
import { getQuizDetailError, getQuizAttemptError } from '../lib/quizzes';
import { formatDateTime } from '@/lib/formatters';

const PAGE_SIZE = 10;

export function QuizDetailPage() {
  const { quizId = '' } = useParams<{ quizId: string }>();
  const navigate = useNavigate();
  const [offset, setOffset] = useState(0);

  const quizQuery = useQuizDetailQuery(quizId);
  const attemptsQuery = useQuizAttemptsQuery(quizId, {
    limit: PAGE_SIZE,
    offset,
  });
  const startMutation = useStartQuizAttemptMutation();

  if (!quizId) {
    return <div className="p-6">Quiz not found.</div>;
  }

  if (quizQuery.isPending) {
    return (
      <div role="status" aria-label="Loading quiz" className="space-y-3">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-24 rounded-2xl" />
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

  const quiz = quizQuery.data;
  const inProgressAttempt = attemptsQuery.data?.items.find(
    (attempt) => attempt.status === 'in_progress',
  );

  function handleStart() {
    startMutation.mutate(
      { quizId },
      {
        onSuccess: (attempt) => {
          navigate(`/quizzes/${quizId}/attempts/${attempt.id}`);
        },
      },
    );
  }

  return (
    <div className="animate-rise-in space-y-6">
      <PageHeader
        eyebrow="Quiz"
        title={quiz.title}
        description={`${quiz.questions.length} question${
          quiz.questions.length === 1 ? '' : 's'
        }`}
      />

      <Card>
        <CardContent className="p-5">
          <p className="text-sm leading-6 text-muted-foreground">
            Answer each question and submit for backend scoring. Correct
            answers and explanations appear after submission.
          </p>
          <div className="mt-4 flex flex-wrap gap-3">
            {inProgressAttempt ? (
              <Button asChild>
                <Link to={`/quizzes/${quizId}/attempts/${inProgressAttempt.id}`}>
                  Continue attempt
                </Link>
              </Button>
            ) : (
              <Button
                onClick={handleStart}
                disabled={startMutation.isPending}
              >
                {startMutation.isPending ? 'Starting…' : 'Start quiz'}
              </Button>
            )}
            <Button asChild variant="outline">
              <Link to="/quizzes">Back to quizzes</Link>
            </Button>
          </div>
          {startMutation.isError ? (
            <p className="mt-3 text-sm text-red-600">
              Could not start the quiz. Please try again.
            </p>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-5">
          <h2 className="text-base font-semibold text-foreground">
            Questions
          </h2>
          <ol className="mt-4 list-none space-y-4 p-0">
            {quiz.questions.map((question, index) => (
              <li key={question.id} className="rounded-xl border border-border/70 p-4">
                <p className="text-sm font-medium text-foreground">
                  {index + 1}. {question.prompt}
                </p>
                {question.options ? (
                  <ul className="mt-3 space-y-2">
                    {question.options.map((option) => (
                      <li
                        key={option}
                        className="rounded-lg border border-border/60 px-3 py-2 text-sm text-muted-foreground"
                      >
                        {option}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-5">
          <h2 className="text-base font-semibold text-foreground">
            Attempt history
          </h2>
          {attemptsQuery.isPending ? (
            <Skeleton className="mt-3 h-20 rounded-xl" />
          ) : attemptsQuery.isError ? (
            <p className="mt-3 text-sm text-red-600">
              {getQuizAttemptError(attemptsQuery.error).message}
            </p>
          ) : attemptsQuery.data.items.length === 0 ? (
            <p className="mt-3 text-sm text-muted-foreground">
              No attempts yet.
            </p>
          ) : (
            <>
              <ul className="mt-3 space-y-2">
                {attemptsQuery.data.items.map((attempt) => (
                  <li key={attempt.id}>
                    <Link
                      to={`/quizzes/${quizId}/attempts/${attempt.id}`}
                      className="flex items-center justify-between rounded-xl border border-border/70 px-3 py-2 text-sm hover:bg-card/80"
                    >
                      <span>
                        {attempt.status === 'submitted'
                          ? `Score ${attempt.score ?? '—'} / ${attempt.question_count ?? '—'}`
                          : attempt.status === 'in_progress'
                            ? 'In progress'
                            : attempt.status === 'expired'
                              ? 'Expired'
                              : attempt.status}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {formatDateTime(attempt.started_at)}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
              {attemptsQuery.data.pagination.total > PAGE_SIZE ? (
                <div className="mt-3 flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    disabled={offset === 0 || attemptsQuery.isFetching}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setOffset(offset + PAGE_SIZE)}
                    disabled={
                      offset + PAGE_SIZE >= attemptsQuery.data.pagination.total ||
                      attemptsQuery.isFetching
                    }
                  >
                    Next
                  </Button>
                </div>
              ) : null}
            </>
          )}
        </CardContent>
      </Card>
    </div>
  );
}