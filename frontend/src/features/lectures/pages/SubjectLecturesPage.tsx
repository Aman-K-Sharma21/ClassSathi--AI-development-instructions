import { CheckCircle2, X } from 'lucide-react';
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { getErrorMessage, isApiError } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { getSubjectAccentColor } from '@/features/subjects/lib/subjectValidation';
import { DeleteLectureDialog } from '../components/DeleteLectureDialog';
import { LectureCard } from '../components/LectureCard';
import { LectureEmptyState } from '../components/LectureEmptyState';
import { LectureFormDialog } from '../components/LectureFormDialog';
import { LectureListError } from '../components/LectureListError';
import { LectureListSkeleton } from '../components/LectureListSkeleton';
import { LecturesPagination } from '../components/LecturesPagination';
import { SubjectLecturesHeader } from '../components/SubjectLecturesHeader';
import {
  useLecturesQuery,
  useSubjectDetailQuery,
} from '../hooks/useLectures';
import type { Lecture } from '../types';

export const LECTURES_PAGE_SIZE = 9;

const NOT_FOUND_MESSAGE =
  'This subject does not exist or is not available to your account.';

function isNotFoundError(error: unknown): boolean {
  return (
    isApiError(error) &&
    (error.status === 404 || error.status === 422)
  );
}

export function SubjectLecturesPage() {
  const { subjectId = '' } = useParams<{ subjectId: string }>();
  const [page, setPage] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [editingLecture, setEditingLecture] = useState<Lecture | null>(
    null,
  );
  const [deletingLecture, setDeletingLecture] = useState<Lecture | null>(
    null,
  );
  const [notice, setNotice] = useState<string | null>(null);

  const params = useMemo(
    () => ({
      limit: LECTURES_PAGE_SIZE,
      offset: page * LECTURES_PAGE_SIZE,
    }),
    [page],
  );
  const subjectQuery = useSubjectDetailQuery(subjectId);
  const lecturesQuery = useLecturesQuery(subjectId, params);

  const subject = subjectQuery.data;
  const lectures = lecturesQuery.data?.items ?? [];
  const pagination = lecturesQuery.data?.pagination;
  const total = pagination?.total ?? 0;

  useEffect(() => {
    if (!notice) {
      return;
    }

    const timeout = window.setTimeout(() => {
      setNotice(null);
    }, 5000);

    return () => window.clearTimeout(timeout);
  }, [notice]);

  useEffect(() => {
    if (!lecturesQuery.data || page === 0) {
      return;
    }

    if (lecturesQuery.data.items.length > 0) {
      return;
    }

    const totalLectures = lecturesQuery.data.pagination.total;
    const lastPage =
      totalLectures > 0
        ? Math.max(
            0,
            Math.ceil(totalLectures / LECTURES_PAGE_SIZE) - 1,
          )
        : 0;

    setPage(lastPage);
  }, [page, lecturesQuery.data]);

  function handleCreated(message: string) {
    setCreateOpen(false);
    setPage(0);
    setNotice(message);
  }

  function handleUpdated(message: string) {
    setEditingLecture(null);
    setNotice(message);
  }

  function handleDeleted(lecture: Lecture) {
    setDeletingLecture(null);
    setNotice(`Lecture “${lecture.title}” deleted.`);

    if (lectures.length === 1 && page > 0) {
      setPage(page - 1);
    }
  }

  let content: ReactNode;

  if (!subjectId) {
    content = (
      <LectureListError
        title="Subject not found"
        message={NOT_FOUND_MESSAGE}
        backToSubjects
      />
    );
  } else if (subjectQuery.isError) {
    const notFound = isNotFoundError(subjectQuery.error);
    content = (
      <LectureListError
        title={notFound ? 'Subject not found' : 'Could not load this subject'}
        message={
          notFound
            ? NOT_FOUND_MESSAGE
            : getErrorMessage(
                subjectQuery.error,
                'Could not load this subject. Please try again.',
              )
        }
        isRetrying={subjectQuery.isFetching}
        onRetry={
          notFound
            ? undefined
            : () => {
                void subjectQuery.refetch();
              }
        }
        backToSubjects={notFound}
      />
    );
  } else if (lecturesQuery.isPending) {
    content = <LectureListSkeleton />;
  } else if (lecturesQuery.isError) {
    if (isNotFoundError(lecturesQuery.error)) {
      content = (
        <LectureListError
          title="Subject not found"
          message={NOT_FOUND_MESSAGE}
          backToSubjects
        />
      );
    } else {
      content = (
        <LectureListError
          title="Could not load lectures"
          message={getErrorMessage(
            lecturesQuery.error,
            'Could not load these lectures. Please try again.',
          )}
          isRetrying={lecturesQuery.isFetching}
          onRetry={() => {
            void lecturesQuery.refetch();
          }}
        />
      );
    }
  } else if (lectures.length === 0) {
    content = (
      <LectureEmptyState
        subjectName={subject?.name ?? 'this subject'}
        onCreate={() => setCreateOpen(true)}
      />
    );
  } else {
    const accentColor = getSubjectAccentColor(subject?.color);

    content = (
      <div className="space-y-5">
        <div
          className={cn(
            'grid gap-4 sm:grid-cols-2 xl:grid-cols-3',
            lecturesQuery.isFetching && 'opacity-70 transition-opacity',
          )}
          aria-busy={lecturesQuery.isFetching}
        >
          {lectures.map((lecture) => (
            <LectureCard
              key={lecture.id}
              lecture={lecture}
              accentColor={accentColor}
              onEdit={setEditingLecture}
              onDelete={setDeletingLecture}
            />
          ))}
        </div>

        {pagination ? (
          <LecturesPagination
            pagination={pagination}
            visibleCount={lectures.length}
            isFetching={lecturesQuery.isFetching}
            onPrevious={() =>
              setPage((current) => Math.max(0, current - 1))
            }
            onNext={() => setPage((current) => current + 1)}
          />
        ) : null}
      </div>
    );
  }

  const subjectIsLoading =
    Boolean(subjectId) && subjectQuery.isPending;

  return (
    <div className="animate-rise-in space-y-6">
      <SubjectLecturesHeader
        subject={subject}
        isLoading={subjectIsLoading}
        lectureCount={lecturesQuery.data ? total : null}
        onCreate={() => setCreateOpen(true)}
      />

      {notice ? (
        <div
          role="status"
          className="flex items-start justify-between gap-3 rounded-xl border border-secondary bg-secondary/45 px-4 py-3 text-sm text-secondary-foreground"
        >
          <span className="flex items-start gap-2.5">
            <CheckCircle2
              className="mt-0.5 size-4 shrink-0"
              aria-hidden="true"
            />
            <span>{notice}</span>
          </span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            aria-label="Dismiss message"
            className="rounded-md p-0.5 text-secondary-foreground/70 outline-none transition-colors hover:text-secondary-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : null}

      {content}

      {createOpen && subjectId ? (
        <LectureFormDialog
          mode="create"
          subjectId={subjectId}
          subjectName={subject?.name}
          onClose={() => setCreateOpen(false)}
          onSaved={handleCreated}
        />
      ) : null}

      {editingLecture ? (
        <LectureFormDialog
          mode="edit"
          subjectId={subjectId}
          subjectName={subject?.name}
          lecture={editingLecture}
          onClose={() => setEditingLecture(null)}
          onSaved={handleUpdated}
        />
      ) : null}

      {deletingLecture ? (
        <DeleteLectureDialog
          lecture={deletingLecture}
          onClose={() => setDeletingLecture(null)}
          onDeleted={handleDeleted}
        />
      ) : null}
    </div>
  );
}
