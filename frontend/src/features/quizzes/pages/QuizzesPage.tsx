import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { PageHeader } from '@/components/shared/PageHeader';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useQuizListQuery } from '../hooks/useQuizzes';
import { getQuizListError } from '../lib/quizzes';
import { formatDateTime } from '@/lib/formatters';

const PAGE_SIZE = 10;

export function QuizzesPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const lectureId = searchParams.get('lectureId') ?? undefined;
  const [offset, setOffset] = useState(0);

  const quizList = useQuizListQuery({
    lecture_id: lectureId,
    limit: PAGE_SIZE,
    offset,
  });

  const items = quizList.data?.items ?? [];
  const pagination = quizList.data?.pagination;
  const total = pagination?.total ?? 0;

  function clearLectureFilter() {
    const next = new URLSearchParams(searchParams);
    next.delete('lectureId');
    setSearchParams(next);
    setOffset(0);
  }

  return (
    <div className="animate-rise-in space-y-6">
      <PageHeader
        eyebrow="Assessment"
        title="Quizzes"
        description="Generate, start, and review quizzes from your lecture transcripts."
      />

      <div className="flex justify-end">
        <Button asChild>
          <Link to="/quizzes/generate">Generate quiz</Link>
        </Button>
      </div>

      {lectureId ? (
        <div className="rounded-2xl border border-border/70 bg-muted/20 p-4 text-sm">
          Showing quizzes for one lecture.{' '}
          <button
            type="button"
            className="font-medium text-primary underline underline-offset-2"
            onClick={clearLectureFilter}
          >
            Clear filter
          </button>
        </div>
      ) : null}

      {quizList.isPending ? (
        <div role="status" aria-label="Loading quizzes" className="space-y-3">
          {[0, 1, 2].map((item) => (
            <Skeleton key={item} className="h-24 rounded-2xl" />
          ))}
        </div>
      ) : quizList.isError ? (
        <FormAlert tone="error">
          <p>{getQuizListError(quizList.error).message}</p>
        </FormAlert>
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="p-6 text-center">
            <p className="text-sm font-medium text-foreground">No quizzes yet</p>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">
              Generate a quiz from a ready lecture transcript.
            </p>
            <Button asChild className="mt-4" variant="outline">
              <Link to="/lectures">Open lectures</Link>
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          <ul className="space-y-3">
            {items.map((quiz) => (
              <li key={quiz.id}>
                <Card className="transition-colors hover:bg-card/80">
                  <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <h2 className="text-base font-semibold text-foreground">
                        {quiz.title}
                      </h2>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {quiz.question_count} question
                        {quiz.question_count === 1 ? '' : 's'} · Saved{' '}
                        {formatDateTime(quiz.created_at)}
                      </p>
                      {quiz.lecture_id ? (
                        <p className="mt-1 text-xs text-muted-foreground">
                          Source lecture:{' '}
                          <Link
                            to={`/lectures/${quiz.lecture_id}`}
                            className="font-medium text-primary underline underline-offset-2"
                          >
                            Open lecture
                          </Link>
                        </p>
                      ) : null}
                    </div>
                    <Button asChild variant="outline" size="sm">
                      <Link to={`/quizzes/${quiz.id}`}>Open quiz</Link>
                    </Button>
                  </CardContent>
                </Card>
              </li>
            ))}
          </ul>

          {total > PAGE_SIZE ? (
            <nav
              aria-label="Quiz pagination"
              className="flex flex-col gap-3 border-t border-border/70 pt-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <p className="text-xs tabular-nums text-muted-foreground">
                Showing {Math.min(offset + 1, total)}–
                {Math.min(offset + items.length, total)} of {total}
              </p>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                  disabled={offset === 0 || quizList.isFetching}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setOffset(offset + PAGE_SIZE)}
                  disabled={offset + PAGE_SIZE >= total || quizList.isFetching}
                >
                  Next
                </Button>
              </div>
            </nav>
          ) : null}
        </>
      )}
    </div>
  );
}