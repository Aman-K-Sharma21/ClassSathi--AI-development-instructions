import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useLecturesQuery } from '@/features/lectures/hooks/useLectures';
import { useFlashcardListQuery } from '../hooks/useFlashcards';
import { useFlashcardProgressQuery } from '../hooks/useFlashcards';
import {
  FLASHCARD_PAGE_SIZE,
  getFlashcardListError,
} from '../lib/flashcards';

const SUBJECT_LIST_LIMIT = 100;
const LECTURE_LIST_LIMIT = 100;

export function FlashcardsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const lectureId = searchParams.get('lectureId') ?? '';
  const [subjectId, setSubjectId] = useState('');
  const [dueOnly, setDueOnly] = useState(false);
  const [offset, setOffset] = useState(0);

  const subjectsQuery = useSubjectsQuery({
    limit: SUBJECT_LIST_LIMIT,
    offset: 0,
  });
  const lecturesQuery = useLecturesQuery(subjectId, {
    limit: LECTURE_LIST_LIMIT,
    offset: 0,
  });

  const listQuery = useFlashcardListQuery({
    lectureId: lectureId || undefined,
    dueBefore: dueOnly ? new Date().toISOString() : undefined,
    limit: FLASHCARD_PAGE_SIZE,
    offset,
  });
  const progressQuery = useFlashcardProgressQuery();

  const subjects = subjectsQuery.data?.items ?? [];
  const lectures = lecturesQuery.data?.items ?? [];
  const items = listQuery.data?.items ?? [];
  const pagination = listQuery.data?.pagination;

  useEffect(() => {
    setOffset(0);
  }, [lectureId, dueOnly]);

  function updateLectureFilter(nextLectureId: string) {
    const next = new URLSearchParams(searchParams);
    if (nextLectureId) {
      next.set('lectureId', nextLectureId);
    } else {
      next.delete('lectureId');
    }
    setSearchParams(next);
    setOffset(0);
  }

  function clearFilters() {
    setSubjectId('');
    setDueOnly(false);
    updateLectureFilter('');
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Flashcards"
        description="Study with spaced-repetition cards generated from your lecture content."
      />

      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <label className="text-xs text-muted-foreground" htmlFor="subject-filter">
            Subject
          </label>
          <select
            id="subject-filter"
            className="rounded-md border px-2 py-1 text-sm"
            value={subjectId}
            onChange={(event) => {
              setSubjectId(event.target.value);
              updateLectureFilter('');
            }}
          >
            <option value="">All subjects</option>
            {subjects.map((subject) => (
              <option key={subject.id} value={subject.id}>
                {subject.name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1">
          <label className="text-xs text-muted-foreground" htmlFor="lecture-filter">
            Lecture
          </label>
          <select
            id="lecture-filter"
            className="rounded-md border px-2 py-1 text-sm"
            value={lectureId}
            onChange={(event) => updateLectureFilter(event.target.value)}
            disabled={!subjectId}
          >
            <option value="">All lectures</option>
            {lectures.map((lecture) => (
              <option key={lecture.id} value={lecture.id}>
                {lecture.title}
              </option>
            ))}
          </select>
        </div>

        <Button
          variant={dueOnly ? 'default' : 'outline'}
          onClick={() => setDueOnly((value) => !value)}
        >
          Due cards
        </Button>

        <Button variant="outline" onClick={clearFilters}>
          Clear filters
        </Button>
      </div>

      {progressQuery.data ? (
        <div className="grid gap-3 sm:grid-cols-3">
          <Card className="p-4">
            <p className="text-xs text-muted-foreground">Total cards</p>
            <p className="text-2xl font-semibold">
              {progressQuery.data.total_flashcards}
            </p>
          </Card>
          <Card className="p-4">
            <p className="text-xs text-muted-foreground">Due now</p>
            <p className="text-2xl font-semibold">
              {progressQuery.data.due_flashcards}
            </p>
          </Card>
          <Card className="p-4">
            <p className="text-xs text-muted-foreground">Reviews today</p>
            <p className="text-2xl font-semibold">
              {progressQuery.data.reviews_today}
            </p>
          </Card>
        </div>
      ) : null}

      {listQuery.isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 3 }).map((_, index) => (
            <Skeleton key={index} className="h-24 w-full" />
          ))}
        </div>
      ) : listQuery.isError ? (
        <p className="text-sm text-destructive">
          {getFlashcardListError(listQuery.error)}
        </p>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed p-8 text-center text-sm text-muted-foreground">
          No flashcards found.
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((card) => (
            <Card key={card.id} className="p-4">
              <p className="font-medium">{card.front}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Due {new Date(card.due_at).toLocaleString()}
              </p>
              <div className="mt-3">
                <Button asChild size="sm" variant="outline">
                  <Link to={`/flashcards/${card.id}`}>Open</Link>
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      {pagination && pagination.total > FLASHCARD_PAGE_SIZE ? (
        <div className="flex justify-between">
          <Button
            variant="outline"
            disabled={offset === 0}
            onClick={() => setOffset((value) => Math.max(0, value - FLASHCARD_PAGE_SIZE))}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            disabled={offset + FLASHCARD_PAGE_SIZE >= pagination.total}
            onClick={() => setOffset((value) => value + FLASHCARD_PAGE_SIZE)}
          >
            Next
          </Button>
        </div>
      ) : null}
    </div>
  );
}