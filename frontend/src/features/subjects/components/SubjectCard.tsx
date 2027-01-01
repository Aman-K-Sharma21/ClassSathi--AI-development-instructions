import { ArrowUpRight, BookOpen, Pencil, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { formatDate } from '@/lib/formatters';
import { cn } from '@/lib/utils';
import {
  getSubjectAccentColor,
  isHexSubjectColor,
} from '../lib/subjectValidation';
import type { Subject } from '../types';

interface SubjectCardProps {
  subject: Subject;
  onEdit: (subject: Subject) => void;
  onDelete: (subject: Subject) => void;
}

export function SubjectCard({ subject, onEdit, onDelete }: SubjectCardProps) {
  const accentColor = getSubjectAccentColor(subject.color);
  const hasColor = isHexSubjectColor(subject.color);

  return (
    <article className="group relative flex h-full flex-col overflow-hidden rounded-2xl border border-border/80 bg-card text-card-foreground shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/25 hover:shadow-soft">
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-1"
        style={{ backgroundColor: accentColor }}
      />

      <div className="flex flex-1 flex-col gap-4 p-5 pt-6 sm:p-6 sm:pt-7">
        <div className="flex items-start justify-between gap-3">
          <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/10">
            <BookOpen className="size-5" aria-hidden="true" />
          </span>

          <div className="flex shrink-0 items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-9 text-muted-foreground hover:text-foreground"
              onClick={() => onEdit(subject)}
              aria-label={`Edit ${subject.name}`}
              title="Edit subject"
            >
              <Pencil aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-9 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              onClick={() => onDelete(subject)}
              aria-label={`Delete ${subject.name}`}
              title="Delete subject"
            >
              <Trash2 aria-hidden="true" />
            </Button>
          </div>
        </div>

        <div className="min-w-0 space-y-1.5">
          <h2 className="line-clamp-2 text-balance text-base font-semibold leading-snug tracking-[-0.01em] text-foreground">
            {subject.name}
          </h2>
          <p
            className={cn(
              'line-clamp-3 text-sm leading-6',
              subject.description
                ? 'text-muted-foreground'
                : 'text-muted-foreground/70',
            )}
          >
            {subject.description ?? 'No description added yet.'}
          </p>
        </div>

        <div className="mt-auto space-y-4 pt-1">
          <p className="text-xs text-muted-foreground">
            Updated {formatDate(subject.updated_at)}
          </p>

          <div className="flex items-center justify-between gap-3 border-t border-border/70 pt-4">
            <Button asChild size="sm">
              <Link to={`/subjects/${subject.id}/lectures`}>
                Open lectures
                <ArrowUpRight aria-hidden="true" />
              </Link>
            </Button>

            {hasColor ? (
              <span
                role="img"
                aria-label={`Subject colour ${subject.color}`}
                title={subject.color ?? undefined}
                className="block size-3 shrink-0 rounded-full ring-2 ring-background"
                style={{ backgroundColor: accentColor }}
              />
            ) : null}
          </div>
        </div>
      </div>
    </article>
  );
}
