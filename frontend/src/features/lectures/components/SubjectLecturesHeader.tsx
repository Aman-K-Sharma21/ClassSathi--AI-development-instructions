import { BookOpen, ChevronRight, Library, Plus } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  getSubjectAccentColor,
} from '@/features/subjects/lib/subjectValidation';
import type { Subject } from '@/features/subjects/types';

interface SubjectLecturesHeaderProps {
  subject?: Subject | null;
  isLoading: boolean;
  lectureCount: number | null;
  onCreate: () => void;
}

const breadcrumbLinkClass =
  'rounded-md outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background';

export function SubjectLecturesHeader({
  subject,
  isLoading,
  lectureCount,
  onCreate,
}: SubjectLecturesHeaderProps) {
  if (isLoading) {
    return (
      <div className="space-y-4">
        <Breadcrumb subjectName={null} />
        <div
          role="status"
          aria-label="Loading subject"
          className="relative overflow-hidden rounded-2xl border border-border/80 bg-card p-5 shadow-card sm:p-6"
        >
          <span className="sr-only">Loading subject details…</span>
          <div className="flex items-start gap-4">
            <Skeleton className="size-12 shrink-0 rounded-xl" />
            <div className="flex-1 space-y-3">
              <Skeleton className="h-3 w-24" />
              <Skeleton className="h-7 w-56 max-w-full" />
              <Skeleton className="h-4 w-80 max-w-full" />
              <Skeleton className="h-8 w-28 rounded-full" />
            </div>
          </div>
          <Skeleton className="mt-5 h-10 w-full rounded-lg sm:absolute sm:right-6 sm:top-6 sm:mt-0 sm:w-32" />
        </div>
      </div>
    );
  }

  if (!subject) {
    return (
      <div className="space-y-4">
        <Breadcrumb subjectName={null} />
        <header className="rounded-2xl border border-border/80 bg-card p-5 shadow-card sm:p-6">
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-primary">
            Subject lectures
          </p>
          <h1 className="mt-2 text-2xl font-semibold tracking-[-0.025em] text-foreground sm:text-[1.75rem]">
            Subject lectures
          </h1>
        </header>
      </div>
    );
  }

  const accentColor = getSubjectAccentColor(subject.color);

  return (
    <div className="space-y-4">
      <Breadcrumb subjectName={subject.name} />

      <header className="relative overflow-hidden rounded-2xl border border-border/80 bg-card text-card-foreground shadow-card">
        <span
          aria-hidden="true"
          className="absolute inset-x-0 top-0 h-1.5"
          style={{ backgroundColor: accentColor }}
        />

        <div className="relative flex flex-col gap-5 p-5 pt-6 sm:p-6 sm:pt-7 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex min-w-0 items-start gap-4">
            <span className="flex size-12 shrink-0 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
              <BookOpen className="size-6" aria-hidden="true" />
            </span>

            <div className="min-w-0 space-y-2">
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-primary">
                Subject lectures
              </p>
              <h1 className="text-balance text-2xl font-semibold tracking-[-0.025em] text-foreground sm:text-[1.75rem]">
                {subject.name}
              </h1>
              <p className="max-w-2xl text-pretty text-sm leading-6 text-muted-foreground">
                {subject.description ?? (
                  <span className="text-muted-foreground/70">
                    No description added for this subject yet.
                  </span>
                )}
              </p>
              {lectureCount !== null ? (
                <div className="pt-1">
                  <Badge variant="outline" className="h-8 px-3 text-xs">
                    <Library aria-hidden="true" />
                    {lectureCount}{' '}
                    {lectureCount === 1 ? 'lecture' : 'lectures'}
                  </Badge>
                </div>
              ) : null}
            </div>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2 lg:pt-1">
            <Button type="button" onClick={onCreate}>
              <Plus aria-hidden="true" />
              Add lecture
            </Button>
          </div>
        </div>
      </header>
    </div>
  );
}

function Breadcrumb({ subjectName }: { subjectName: string | null }) {
  return (
    <nav
      aria-label="Breadcrumb"
      className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground"
    >
      <Link to="/subjects" className={breadcrumbLinkClass}>
        Subjects
      </Link>
      <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
      {subjectName ? (
        <span
          aria-current="page"
          className="min-w-0 truncate font-medium text-foreground"
        >
          {subjectName}
        </span>
      ) : (
        <span className="font-medium text-muted-foreground">Subject</span>
      )}
    </nav>
  );
}
