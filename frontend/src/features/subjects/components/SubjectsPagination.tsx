import { ChevronLeft, ChevronRight, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { PaginationMeta } from '@/types/api';

interface SubjectsPaginationProps {
  pagination: PaginationMeta;
  visibleCount: number;
  isFetching: boolean;
  onPrevious: () => void;
  onNext: () => void;
}

export function SubjectsPagination({
  pagination,
  visibleCount,
  isFetching,
  onPrevious,
  onNext,
}: SubjectsPaginationProps) {
  if (pagination.total <= 0 || visibleCount <= 0) {
    return null;
  }

  const firstItem = pagination.offset + 1;
  const lastItem = pagination.offset + visibleCount;
  const canGoPrevious = pagination.offset > 0;
  const canGoNext = pagination.offset + pagination.limit < pagination.total;

  return (
    <nav
      aria-label="Subjects pagination"
      className="flex flex-col gap-3 rounded-xl border border-border/70 bg-card px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
    >
      <p className="text-xs text-muted-foreground">
        Showing{' '}
        <span className="font-medium text-foreground">
          {firstItem}–{lastItem}
        </span>{' '}
        of <span className="font-medium text-foreground">{pagination.total}</span>{' '}
        {pagination.total === 1 ? 'subject' : 'subjects'}
      </p>

      <div className="flex items-center gap-2">
        {isFetching ? (
          <Loader2
            className="mr-1 size-3.5 animate-spin text-muted-foreground"
            aria-hidden="true"
          />
        ) : null}
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onPrevious}
          disabled={!canGoPrevious || isFetching}
        >
          <ChevronLeft aria-hidden="true" />
          Previous
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onNext}
          disabled={!canGoNext || isFetching}
        >
          Next
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
    </nav>
  );
}
