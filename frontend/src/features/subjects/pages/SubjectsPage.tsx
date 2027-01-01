import { CheckCircle2, Library, Plus, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { PageHeader } from '@/components/shared/PageHeader';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { getErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/utils';
import { DeleteSubjectDialog } from '../components/DeleteSubjectDialog';
import { SubjectCard } from '../components/SubjectCard';
import { SubjectEmptyState } from '../components/SubjectEmptyState';
import { SubjectFormDialog } from '../components/SubjectFormDialog';
import { SubjectListError } from '../components/SubjectListError';
import { SubjectListSkeleton } from '../components/SubjectListSkeleton';
import { SubjectsPagination } from '../components/SubjectsPagination';
import { useSubjectsQuery } from '../hooks/useSubjects';
import type { Subject } from '../types';

export const SUBJECTS_PAGE_SIZE = 9;

export function SubjectsPage() {
  const [page, setPage] = useState(0);
  const [createOpen, setCreateOpen] = useState(false);
  const [editingSubject, setEditingSubject] = useState<Subject | null>(null);
  const [deletingSubject, setDeletingSubject] = useState<Subject | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const params = useMemo(
    () => ({
      limit: SUBJECTS_PAGE_SIZE,
      offset: page * SUBJECTS_PAGE_SIZE,
    }),
    [page],
  );
  const subjectsQuery = useSubjectsQuery(params);

  const subjects = subjectsQuery.data?.items ?? [];
  const pagination = subjectsQuery.data?.pagination;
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
    if (!subjectsQuery.data || page === 0) {
      return;
    }

    if (subjectsQuery.data.items.length > 0) {
      return;
    }

    const totalSubjects = subjectsQuery.data.pagination.total;
    const lastPage =
      totalSubjects > 0
        ? Math.max(
            0,
            Math.ceil(totalSubjects / SUBJECTS_PAGE_SIZE) - 1,
          )
        : 0;

    setPage(lastPage);
  }, [page, subjectsQuery.data]);

  function handleCreated(message: string) {
    setCreateOpen(false);
    setPage(0);
    setNotice(message);
  }

  function handleUpdated(message: string) {
    setEditingSubject(null);
    setNotice(message);
  }

  function handleDeleted(subject: Subject) {
    setDeletingSubject(null);
    setNotice(`Subject “${subject.name}” deleted.`);

    if (subjects.length === 1 && page > 0) {
      setPage(page - 1);
    }
  }

  return (
    <div className="animate-rise-in space-y-7">
      <PageHeader
        eyebrow="Learn"
        title="My Subjects"
        description="Group your lectures by course, unit, or topic. Each subject keeps its recordings and study tools together."
        actions={
          <>
            {subjectsQuery.data ? (
              <Badge variant="outline" className="h-9 px-3 text-xs">
                <Library aria-hidden="true" />
                {total} {total === 1 ? 'subject' : 'subjects'}
              </Badge>
            ) : null}
            <Button type="button" onClick={() => setCreateOpen(true)}>
              <Plus aria-hidden="true" />
              Create subject
            </Button>
          </>
        }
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

      {subjectsQuery.isPending ? (
        <SubjectListSkeleton />
      ) : subjectsQuery.isError ? (
        <SubjectListError
          message={getErrorMessage(
            subjectsQuery.error,
            'Could not load your subjects. Please try again.',
          )}
          isRetrying={subjectsQuery.isFetching}
          onRetry={() => {
            void subjectsQuery.refetch();
          }}
        />
      ) : subjects.length === 0 ? (
        <SubjectEmptyState onCreate={() => setCreateOpen(true)} />
      ) : (
        <div className="space-y-5">
          <div
            className={cn(
              'grid gap-4 sm:grid-cols-2 xl:grid-cols-3',
              subjectsQuery.isFetching && 'opacity-70 transition-opacity',
            )}
            aria-busy={subjectsQuery.isFetching}
          >
            {subjects.map((subject) => (
              <SubjectCard
                key={subject.id}
                subject={subject}
                onEdit={setEditingSubject}
                onDelete={setDeletingSubject}
              />
            ))}
          </div>

          {pagination ? (
            <SubjectsPagination
              pagination={pagination}
              visibleCount={subjects.length}
              isFetching={subjectsQuery.isFetching}
              onPrevious={() => setPage((current) => Math.max(0, current - 1))}
              onNext={() => setPage((current) => current + 1)}
            />
          ) : null}
        </div>
      )}

      {createOpen ? (
        <SubjectFormDialog
          mode="create"
          onClose={() => setCreateOpen(false)}
          onSaved={handleCreated}
        />
      ) : null}

      {editingSubject ? (
        <SubjectFormDialog
          mode="edit"
          subject={editingSubject}
          onClose={() => setEditingSubject(null)}
          onSaved={handleUpdated}
        />
      ) : null}

      {deletingSubject ? (
        <DeleteSubjectDialog
          subject={deletingSubject}
          onClose={() => setDeletingSubject(null)}
          onDeleted={handleDeleted}
        />
      ) : null}
    </div>
  );
}
