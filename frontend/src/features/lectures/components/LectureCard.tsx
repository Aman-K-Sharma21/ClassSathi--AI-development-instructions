import {
  ArrowUpRight,
  CalendarClock,
  LockKeyhole,
  Pencil,
  Trash2,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { formatDate, formatDateTime } from '@/lib/formatters';
import { cn } from '@/lib/utils';
import {
  PROCESSING_LOCK_HINT,
  isLectureProcessingActive,
} from '../lib/lectureValidation';
import type { Lecture } from '../types';
import { LectureStatusBadge } from './LectureStatusBadge';

interface LectureCardProps {
  lecture: Lecture;
  accentColor: string;
  onEdit: (lecture: Lecture) => void;
  onDelete: (lecture: Lecture) => void;
}

export function LectureCard({
  lecture,
  accentColor,
  onEdit,
  onDelete,
}: LectureCardProps) {
  const processingActive = isLectureProcessingActive(
    lecture.processing_status,
  );
  const lockMessageId = `lecture-lock-${lecture.id}`;
  const workspacePath = `/lectures/${lecture.id}`;

  return (
    <article className="group relative flex h-full flex-col overflow-hidden rounded-2xl border border-border/80 bg-card text-card-foreground shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/25 hover:shadow-soft">
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-0 w-1"
        style={{ backgroundColor: accentColor }}
      />

      <div className="flex flex-1 flex-col gap-4 p-5 pl-6 sm:p-6 sm:pl-7">
        <div className="flex items-start justify-between gap-3">
          <LectureStatusBadge status={lecture.processing_status} />

          <div className="flex shrink-0 items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-9 text-muted-foreground hover:text-foreground"
              onClick={() => onEdit(lecture)}
              disabled={processingActive}
              aria-label={`Edit ${lecture.title}`}
              aria-describedby={processingActive ? lockMessageId : undefined}
              title={
                processingActive
                  ? PROCESSING_LOCK_HINT
                  : 'Edit lecture metadata'
              }
            >
              <Pencil aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-9 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              onClick={() => onDelete(lecture)}
              aria-label={`Delete ${lecture.title}`}
              title="Delete lecture"
            >
              <Trash2 aria-hidden="true" />
            </Button>
          </div>
        </div>

        <div className="min-w-0 space-y-1.5">
          <h2 className="line-clamp-2 text-balance text-base font-semibold leading-snug tracking-[-0.01em] text-foreground">
            <Link
              to={workspacePath}
              className="rounded-sm outline-none transition-colors hover:text-primary focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card"
            >
              {lecture.title}
            </Link>
          </h2>
          <p
            className={cn(
              'line-clamp-3 text-sm leading-6',
              lecture.description
                ? 'text-muted-foreground'
                : 'text-muted-foreground/70',
            )}
          >
            {lecture.description ?? 'No description added yet.'}
          </p>
        </div>

        {processingActive ? (
          <p
            id={lockMessageId}
            className="flex items-start gap-2 rounded-lg border border-primary/15 bg-primary/5 px-3 py-2 text-xs leading-5 text-muted-foreground"
          >
            <LockKeyhole
              className="mt-0.5 size-3.5 shrink-0 text-primary"
              aria-hidden="true"
            />
            <span>{PROCESSING_LOCK_HINT}</span>
          </p>
        ) : null}

        <div className="mt-auto space-y-4 pt-1">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1.5">
              <CalendarClock className="size-3.5" aria-hidden="true" />
              {lecture.recorded_at
                ? `Recorded ${formatDateTime(lecture.recorded_at)}`
                : 'No recording date'}
            </span>
            <span>Added {formatDate(lecture.created_at)}</span>
          </div>

          <div className="flex items-center justify-between gap-3 border-t border-border/70 pt-4">
            <Button asChild size="sm">
              <Link to={workspacePath}>
                Open workspace
                <ArrowUpRight aria-hidden="true" />
              </Link>
            </Button>
            <span className="truncate text-xs text-muted-foreground">
              Updated {formatDate(lecture.updated_at)}
            </span>
          </div>
        </div>
      </div>
    </article>
  );
}
