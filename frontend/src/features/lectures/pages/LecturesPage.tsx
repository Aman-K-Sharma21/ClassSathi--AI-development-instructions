import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQueries } from '@tanstack/react-query';
import { BookOpen, FileText, Plus } from 'lucide-react';
import { PageHeader } from '@/components/shared/PageHeader';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { lectureKeys } from '../hooks/useLectures';
import { listLectures } from '../services/lectureService';
import type { Lecture, LectureProcessingStatus } from '../types';

const SUBJECT_LIMIT = 100;
const LECTURE_LIMIT = 50;

const STATUS_LABELS: Record<LectureProcessingStatus, string> = {
  awaiting_upload: 'Awaiting upload',
  queued: 'Queued',
  transcribing: 'Transcribing',
  generating_notes: 'Generating notes',
  indexing: 'Indexing',
  ready: 'Ready',
  failed: 'Failed',
};

const STATUS_STYLES: Record<LectureProcessingStatus, string> = {
  awaiting_upload: 'border-slate-200 bg-slate-100 text-slate-600',
  queued: 'border-amber-200 bg-amber-50 text-amber-700',
  transcribing: 'border-blue-200 bg-blue-50 text-blue-700',
  generating_notes: 'border-blue-200 bg-blue-50 text-blue-700',
  indexing: 'border-blue-200 bg-blue-50 text-blue-700',
  ready: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  failed: 'border-red-200 bg-red-50 text-red-700',
};

function formatUpdated(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function LectureStudioCard({ lecture }: { lecture: Lecture }) {
  return (
    <Card className="flex h-full flex-col p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-base font-semibold leading-6 text-foreground">
            {lecture.title}
          </h3>
          {lecture.description ? (
            <p className="mt-1 text-sm leading-6 text-muted-foreground">
              {lecture.description}
            </p>
          ) : null}
        </div>
        <Badge
          variant="outline"
          className={STATUS_STYLES[lecture.processing_status]}
        >
          {STATUS_LABELS[lecture.processing_status]}
        </Badge>
      </div>

      <p className="mt-3 text-xs text-muted-foreground">
        Updated {formatUpdated(lecture.updated_at)}
      </p>

      <div className="mt-4 flex flex-wrap gap-2">
        <Button asChild size="sm">
          <Link to={`/lectures/${lecture.id}`}>Open workspace</Link>
        </Button>
        <Button asChild size="sm" variant="outline">
          <Link to={`/lectures/${lecture.id}/notes`}>
            <FileText aria-hidden="true" />
            Notes
          </Link>
        </Button>
      </div>
    </Card>
  );
}

export function LecturesPage() {
  const [subjectFilter, setSubjectFilter] = useState('');
  const subjectsQuery = useSubjectsQuery({
    limit: SUBJECT_LIMIT,
    offset: 0,
  });
  const subjects = useMemo(
    () => subjectsQuery.data?.items ?? [],
    [subjectsQuery.data],
  );
  const visibleSubjects = subjectFilter
    ? subjects.filter((subject) => subject.id === subjectFilter)
    : subjects;

  const lectureQueries = useQueries({
    queries: visibleSubjects.map((subject) => ({
      queryKey: lectureKeys.list(subject.id, {
        limit: LECTURE_LIMIT,
        offset: 0,
      }),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        listLectures(
          subject.id,
          { limit: LECTURE_LIMIT, offset: 0 },
          signal,
        ),
      staleTime: 30_000,
    })),
  });

  const sections = visibleSubjects.map((subject, index) => ({
    subject,
    lectures: lectureQueries[index]?.data?.items ?? [],
  }));
  const totalLectures = sections.reduce(
    (count, section) => count + section.lectures.length,
    0,
  );
  const isLoading =
    subjectsQuery.isPending ||
    (visibleSubjects.length > 0 &&
      lectureQueries.some((query) => query.isPending));
  const hasError =
    subjectsQuery.isError || lectureQueries.some((query) => query.isError);

  const handleRetry = () => {
    if (subjectsQuery.isError) void subjectsQuery.refetch();
    for (const query of lectureQueries) {
      if (query.isError) void query.refetch();
    }
  };

  return (
    <div className="animate-rise-in space-y-6">
      <PageHeader
        eyebrow="Learn"
        title="Lecture Studio"
        description="Open your subjects, follow recording and processing status, and go straight to transcripts, notes, quizzes, and AI study tools."
        actions={
          <Button asChild>
            <Link to="/subjects">
              <Plus aria-hidden="true" />
              Add a lecture
            </Link>
          </Button>
        }
      />

      {subjectsQuery.isSuccess && subjects.length > 0 ? (
        <Card className="p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div className="w-full sm:max-w-xs">
              <label
                htmlFor="lecture-studio-subject"
                className="text-xs font-medium text-muted-foreground"
              >
                Subject
              </label>
              <select
                id="lecture-studio-subject"
                className="mt-1 h-10 w-full rounded-lg border border-input bg-card px-3 text-sm text-foreground outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring"
                value={subjectFilter}
                onChange={(event) => setSubjectFilter(event.target.value)}
              >
                <option value="">All subjects</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>
            <p className="text-sm text-muted-foreground">
              {totalLectures} lecture{totalLectures === 1 ? '' : 's'} across{' '}
              {visibleSubjects.length} subject
              {visibleSubjects.length === 1 ? '' : 's'}
            </p>
          </div>
        </Card>
      ) : null}

      {isLoading ? (
        <div className="grid gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-40 w-full rounded-2xl" />
          ))}
        </div>
      ) : hasError ? (
        <Card className="p-6 text-center">
          <p className="text-sm text-muted-foreground">
            Could not load your lecture studio right now. Please try again.
          </p>
          <Button className="mt-4" variant="outline" onClick={handleRetry}>
            Try again
          </Button>
        </Card>
      ) : subjects.length === 0 ? (
        <Card className="flex flex-col items-center px-6 py-12 text-center">
          <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
            <BookOpen className="size-6" aria-hidden="true" />
          </div>
          <h2 className="mt-4 text-lg font-semibold text-foreground">
            No subjects yet
          </h2>
          <p className="mt-1 max-w-md text-sm leading-6 text-muted-foreground">
            Create a subject first, then add a lecture and upload your audio to
            start transcripts, notes, quizzes, and flashcards.
          </p>
          <Button asChild className="mt-5">
            <Link to="/subjects">Go to My Subjects</Link>
          </Button>
        </Card>
      ) : (
        <div className="space-y-6">
          {sections.map(({ subject, lectures }) => (
            <section key={subject.id} aria-label={subject.name}>
              <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold text-foreground">
                    {subject.name}
                  </h2>
                  {subject.description ? (
                    <p className="mt-0.5 text-sm text-muted-foreground">
                      {subject.description}
                    </p>
                  ) : null}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button asChild size="sm" variant="outline">
                    <Link to={`/subjects/${subject.id}/lectures`}>
                      Open subject
                    </Link>
                  </Button>
                  <Button asChild size="sm">
                    <Link to={`/subjects/${subject.id}/lectures`}>
                      <Plus aria-hidden="true" />
                      Add lecture
                    </Link>
                  </Button>
                </div>
              </div>

              {lectures.length === 0 ? (
                <Card className="p-6 text-center text-sm text-muted-foreground">
                  No lectures in this subject yet. Add a lecture to upload audio
                  and start processing.
                </Card>
              ) : (
                <div className="grid gap-4 md:grid-cols-2">
                  {lectures.map((lecture) => (
                    <LectureStudioCard key={lecture.id} lecture={lecture} />
                  ))}
                </div>
              )}
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
