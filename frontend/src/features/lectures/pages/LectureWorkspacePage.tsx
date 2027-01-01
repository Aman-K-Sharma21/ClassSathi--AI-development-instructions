import {
  ArrowLeft,
  BookOpen,
  ChevronRight,
  FileText,
} from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { LectureNotes } from '@/features/notes/components/LectureNotes';
import { LectureQuizzes } from '../components/LectureQuizzes';
import { LectureFlashcards } from '@/features/flashcards/components/LectureFlashcards';
import type { NoteSourceRef } from '@/features/notes/types';
import { PageHeader } from '@/components/shared/PageHeader';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
} from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { getErrorMessage, isApiError } from '@/lib/errors';
import { formatDate, formatDateTime } from '@/lib/formatters';
import { LectureAudioUpload } from '../components/LectureAudioUpload';
import { LectureListError } from '../components/LectureListError';
import { LectureProcessingStatus } from '../components/LectureProcessingStatus';
import { LectureStatusBadge } from '../components/LectureStatusBadge';
import {
  LectureTranscript,
  type TranscriptFocusRequest,
} from '../components/LectureTranscript';
import {
  useLectureQuery,
  useSubjectDetailQuery,
} from '../hooks/useLectures';

const breadcrumbLinkClass =
  'rounded-md outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background';

function isNotFoundError(error: unknown): boolean {
  return (
    isApiError(error) &&
    (error.status === 404 || error.status === 422)
  );
}

function WorkspaceLoading() {
  return (
    <div
      role="status"
      aria-label="Loading lecture"
      className="animate-rise-in space-y-6"
    >
      <span className="sr-only">Loading lecture…</span>
      <Skeleton className="h-4 w-44" />
      <div className="space-y-3">
        <Skeleton className="h-3 w-28" />
        <Skeleton className="h-8 w-80 max-w-full" />
        <Skeleton className="h-4 w-96 max-w-full" />
      </div>
      <div className="rounded-2xl border border-border/80 bg-card p-6 shadow-card">
        <div className="grid gap-8 lg:grid-cols-[1.15fr_0.85fr]">
          <div className="space-y-4">
            <Skeleton className="size-12 rounded-2xl" />
            <Skeleton className="h-6 w-64 max-w-full" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-4/5" />
          </div>
          <div className="space-y-4 border-t border-border/70 pt-6 lg:border-l lg:border-t-0 lg:pl-8 lg:pt-0">
            <Skeleton className="h-3 w-28" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        </div>
      </div>
    </div>
  );
}

export function LectureWorkspacePage() {
  const { lectureId = '' } = useParams<{ lectureId: string }>();
  const lectureQuery = useLectureQuery(lectureId);
  const subjectId = lectureQuery.data?.subject_id ?? '';
  const subjectQuery = useSubjectDetailQuery(subjectId);
  const [searchParams] = useSearchParams();
  const [transcriptFocus, setTranscriptFocus] =
    useState<TranscriptFocusRequest | null>(null);
  const focusRequestIdRef = useRef(0);

  useEffect(() => {
    const startValue =
      searchParams.get('transcriptStart') ??
      searchParams.get('start') ??
      searchParams.get('startSeconds') ??
      searchParams.get('start_seconds');
    const endValue =
      searchParams.get('transcriptEnd') ??
      searchParams.get('end') ??
      searchParams.get('endSeconds') ??
      searchParams.get('end_seconds');
    const start = Number(startValue);
    const end = Number(endValue);

    if (Number.isFinite(start) && Number.isFinite(end)) {
      focusRequestIdRef.current += 1;
      setTranscriptFocus({
        start_seconds: start,
        end_seconds: end,
        requestId: focusRequestIdRef.current,
      });
    }
  }, [searchParams]);

  function handleNavigateToSource(source: NoteSourceRef) {
    focusRequestIdRef.current += 1;
    setTranscriptFocus({
      start_seconds: source.start_seconds,
      end_seconds: source.end_seconds,
      requestId: focusRequestIdRef.current,
    });
  }

  if (!lectureId) {
    return (
      <div className="animate-rise-in space-y-6">
        <LectureListError
          title="Lecture not found"
          message="This lecture does not exist or is not available to your account."
          backToSubjects
        />
      </div>
    );
  }

  if (lectureQuery.isPending) {
    return <WorkspaceLoading />;
  }

  if (lectureQuery.isError) {
    const notFound = isNotFoundError(lectureQuery.error);

    return (
      <div className="animate-rise-in space-y-6">
        <nav
          aria-label="Breadcrumb"
          className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground"
        >
          <Link to="/subjects" className={breadcrumbLinkClass}>
            Subjects
          </Link>
          <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="font-medium text-muted-foreground">Lecture</span>
        </nav>

        <LectureListError
          title={notFound ? 'Lecture not found' : 'Could not load this lecture'}
          message={
            notFound
              ? 'This lecture does not exist or is not available to your account.'
              : getErrorMessage(
                  lectureQuery.error,
                  'Could not load this lecture. Please try again.',
                )
          }
          isRetrying={lectureQuery.isFetching}
          onRetry={
            notFound
              ? undefined
              : () => {
                  void lectureQuery.refetch();
                }
          }
          backToSubjects
        />
      </div>
    );
  }

  const lecture = lectureQuery.data;
  const subjectName = subjectQuery.data?.name;
  const subjectPath = `/subjects/${lecture.subject_id}/lectures`;
  const subjectDetail =
    subjectName ??
    (subjectQuery.isError ? 'Unavailable' : 'Loading subject…');

  return (
    <div className="animate-rise-in space-y-7">
      <nav
        aria-label="Breadcrumb"
        className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground"
      >
        <Link to="/subjects" className={breadcrumbLinkClass}>
          Subjects
        </Link>
        <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
        <Link to={subjectPath} className={breadcrumbLinkClass}>
          {subjectName ?? 'Subject lectures'}
        </Link>
        <ChevronRight className="size-3.5 shrink-0" aria-hidden="true" />
        <span
          aria-current="page"
          className="min-w-0 truncate font-medium text-foreground"
        >
          {lecture.title}
        </span>
      </nav>

      <PageHeader
        eyebrow="Lecture workspace"
        title={lecture.title}
        description={
          lecture.description ??
          'No description has been added for this lecture yet.'
        }
        actions={
          <>
            <LectureStatusBadge status={lecture.processing_status} />
            <Button asChild variant="outline">
              <Link to={subjectPath}>
                <ArrowLeft aria-hidden="true" />
                Back to subject
              </Link>
            </Button>
          </>
        }
      />

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <div className="grid lg:grid-cols-[1.15fr_0.85fr]">
            <div className="flex flex-col justify-between gap-8 p-6 sm:p-8">
              <div className="space-y-5">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
                  <FileText className="size-6" aria-hidden="true" />
                </div>
                <div className="space-y-2.5">
                  <h2 className="text-balance text-xl font-semibold tracking-[-0.02em] text-foreground">
                    Transcript and notes
                  </h2>
                  <p className="max-w-xl text-pretty text-sm leading-6 text-muted-foreground">
                    Follow processing, read the transcript, generate AI notes
                    and summaries, and manage the recording in one workspace.
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <Button asChild variant="outline">
                  <Link to={subjectPath}>
                    <ArrowLeft aria-hidden="true" />
                    Back to subject
                  </Link>
                </Button>
                <p className="text-xs leading-5 text-muted-foreground">
                  Notes are generated from the ready transcript and saved as
                  versions.
                </p>
              </div>
            </div>

            <div className="border-t border-border/70 bg-muted/35 p-6 sm:p-8 lg:border-l lg:border-t-0">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                <BookOpen
                  className="size-3.5 text-secondary-foreground"
                  aria-hidden="true"
                />
                Lecture details
              </div>

              <dl className="mt-5 space-y-4 text-sm">
                <div className="flex items-start justify-between gap-4">
                  <dt className="text-muted-foreground">Subject</dt>
                  <dd className="text-right font-medium text-foreground">
                    {subjectDetail}
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4">
                  <dt className="text-muted-foreground">
                    Processing status
                  </dt>
                  <dd>
                    <LectureStatusBadge
                      status={lecture.processing_status}
                    />
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4">
                  <dt className="text-muted-foreground">Recorded</dt>
                  <dd className="text-right font-medium text-foreground">
                    {lecture.recorded_at
                      ? formatDateTime(lecture.recorded_at)
                      : 'Not set'}
                  </dd>
                </div>
                <div className="flex items-start justify-between gap-4">
                  <dt className="text-muted-foreground">Added</dt>
                  <dd className="text-right font-medium text-foreground">
                    {formatDate(lecture.created_at)}
                  </dd>
                </div>
              </dl>

              <div className="mt-6 rounded-xl border border-border/70 bg-card/70 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                  Available in this workspace
                </p>
                <ul className="mt-3 space-y-2 text-xs leading-5 text-muted-foreground">
                  <li>Audio upload, processing status, and transcript</li>
                  <li>AI notes and summaries with version history</li>
                  <li>Retry eligible failed processing jobs</li>
                </ul>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      <LectureProcessingStatus lecture={lecture} />

      <LectureNotes
        lecture={lecture}
        subjectName={subjectDetail}
        onNavigateToSource={handleNavigateToSource}
      />

      <LectureQuizzes lecture={lecture} />
      <LectureFlashcards lecture={lecture} />

      <LectureTranscript
        lecture={lecture}
        subjectName={subjectDetail}
        focusSource={transcriptFocus}
      />

      <LectureAudioUpload lecture={lecture} />
    </div>
  );
}
