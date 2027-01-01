import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useQuizListQuery } from '@/features/quizzes/hooks/useQuizzes';
import { getQuizListError } from '@/features/quizzes/lib/quizzes';
import { formatDateTime } from '@/lib/formatters';
import type { Lecture } from '../types';

const PAGE_SIZE = 5;

export function LectureQuizzes({ lecture }: { lecture: Lecture }) {
  const [offset, setOffset] = useState(0);
  const quizList = useQuizListQuery({
    lecture_id: lecture.id,
    limit: PAGE_SIZE,
    offset,
  });

  const items = quizList.data?.items ?? [];
  const total = quizList.data?.pagination.total ?? 0;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-3">
        <CardTitle>Quizzes</CardTitle>
        <Button asChild size="sm">
          <Link to={`/quizzes/generate?lectureId=${lecture.id}`}>
            Generate quiz
          </Link>
        </Button>
      </CardHeader>
      <CardContent className="space-y-4">
        {quizList.isPending ? (
          <div role="status" aria-label="Loading quizzes" className="space-y-2">
            <Skeleton className="h-16 rounded-xl" />
            <Skeleton className="h-16 rounded-xl" />
          </div>
        ) : quizList.isError ? (
          <FormAlert tone="error">
            <p>{getQuizListError(quizList.error).message}</p>
          </FormAlert>
        ) : items.length === 0 ? (
          <p className="text-sm leading-6 text-muted-foreground">
            No quizzes yet. Generate one from the ready transcript.
          </p>
        ) : (
          <>
            <ul className="space-y-2">
              {items.map((quiz) => (
                <li key={quiz.id}>
                  <Link
                    to={`/quizzes/${quiz.id}`}
                    className="flex flex-col gap-1 rounded-xl border border-border/70 bg-card px-4 py-3 transition-colors hover:bg-card/80 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <span className="text-sm font-medium text-foreground">
                      {quiz.title}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {quiz.question_count} question
                      {quiz.question_count === 1 ? '' : 's'} ·{' '}
                      {formatDateTime(quiz.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            {total > PAGE_SIZE ? (
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs text-muted-foreground">
                  Showing {Math.min(offset + 1, total)}–
                  {Math.min(offset + items.length, total)} of {total}
                </p>
                <div className="flex gap-2">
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
              </div>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}