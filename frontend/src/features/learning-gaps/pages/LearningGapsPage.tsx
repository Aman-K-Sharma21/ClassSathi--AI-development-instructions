import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ChevronLeft,
  ChevronRight,
  Loader2,
  Target,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useLecturesQuery } from '@/features/lectures/hooks/useLectures';
import {
  useDetectLearningGapsMutation,
  useLearningGapsQuery,
} from '../hooks/useLearningGaps';
import {
  LEARNING_GAPS_PAGE_SIZE,
  LEARNING_GAP_CLASSIFICATION_LABELS,
  LEARNING_GAP_CLASSIFICATIONS,
  formatLearningGapWeakReason,
  getLearningGapErrorMessage,
  learningGapClassificationColor,
  lectureIdFromTopicKey,
} from '../lib/learningGaps';
import type { LearningGap, LearningGapClassification } from '../types';

const SUBJECT_LIMIT = 100;
const LECTURE_LIMIT = 100;

function classificationLabel(value: string): string {
  return LEARNING_GAP_CLASSIFICATION_LABELS[value] ?? value;
}

function masteryPercent(score: number): string {
  return `${Math.round(score * 100)}%`;
}

function formatAssessed(value: string | null): string {
  if (!value) return 'Not assessed yet';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

export function LearningGapsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const subjectId = searchParams.get('subjectId') ?? '';
  const classificationParam = searchParams.get('classification') ?? '';
  const classification =
    LEARNING_GAP_CLASSIFICATIONS.includes(
      classificationParam as LearningGapClassification,
    )
      ? (classificationParam as LearningGapClassification)
      : '';
  const offset = Math.max(0, Number(searchParams.get('offset') ?? '0') || 0);

  const [detectSubjectId, setDetectSubjectId] = useState('');
  const [detectLectureId, setDetectLectureId] = useState('');
  const [detectionResult, setDetectionResult] = useState<LearningGap[] | null>(
    null,
  );

  const subjectsQuery = useSubjectsQuery({ limit: SUBJECT_LIMIT, offset: 0 });
  const lecturesQuery = useLecturesQuery(detectSubjectId, {
    limit: LECTURE_LIMIT,
    offset: 0,
  });
  const subjects = subjectsQuery.data?.items ?? [];
  const lectures = lecturesQuery.data?.items ?? [];
  const subjectNameById = new Map(subjects.map((subject) => [subject.id, subject.name]));

  const gapsQuery = useLearningGapsQuery({
    subjectId: subjectId || undefined,
    classification: classification || undefined,
    limit: LEARNING_GAPS_PAGE_SIZE,
    offset,
  });
  const detectMutation = useDetectLearningGapsMutation();

  const items = gapsQuery.data?.items ?? [];
  const pagination = gapsQuery.data?.pagination;
  const total = pagination?.total ?? 0;
  const limit = pagination?.limit ?? LEARNING_GAPS_PAGE_SIZE;

  function updateParams(patch: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setSearchParams(next, { replace: true });
  }

  function handleSubjectChange(value: string) {
    updateParams({ subjectId: value || null, offset: null });
  }

  function handleClassificationChange(value: string) {
    updateParams({ classification: value || null, offset: null });
  }

  function clearFilters() {
    updateParams({ subjectId: null, classification: null, offset: null });
  }

  function goToOffset(nextOffset: number) {
    updateParams({ offset: nextOffset > 0 ? String(nextOffset) : null });
  }

  async function handleDetect() {
    setDetectionResult(null);
    try {
      const result = await detectMutation.mutateAsync({
        subjectId: detectSubjectId || undefined,
        lectureId: detectLectureId || undefined,
      });
      setDetectionResult(result.items);
    } catch {
      // Error is shown from mutation state.
    }
  }

  useEffect(() => {
    if (detectSubjectId) return;
    setDetectLectureId('');
  }, [detectSubjectId]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Learning Gaps"
        description="Review topic mastery calculated from your quiz and flashcard evidence."
      />

      <Card className="p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="text-xs text-muted-foreground" htmlFor="gap-subject">
                Subject
              </label>
              <select
                id="gap-subject"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={subjectId}
                onChange={(event) => handleSubjectChange(event.target.value)}
              >
                <option value="">All subjects</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                className="text-xs text-muted-foreground"
                htmlFor="gap-classification"
              >
                Classification
              </label>
              <select
                id="gap-classification"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                value={classification}
                onChange={(event) =>
                  handleClassificationChange(event.target.value)
                }
              >
                <option value="">All classifications</option>
                {LEARNING_GAP_CLASSIFICATIONS.map((value) => (
                  <option key={value} value={value}>
                    {classificationLabel(value)}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <Button size="sm" variant="outline" onClick={clearFilters}>
            Clear filters
          </Button>
        </div>
      </Card>

      <Card className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <h2 className="text-sm font-semibold">Detect learning gaps</h2>
            <p className="text-xs text-muted-foreground">
              Recalculate mastery from quiz and flashcard evidence. You can
              limit detection to one subject or lecture.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <select
              aria-label="Detection subject"
              className="rounded-md border px-2 py-1 text-sm"
              value={detectSubjectId}
              onChange={(event) => setDetectSubjectId(event.target.value)}
            >
              <option value="">All subjects</option>
              {subjects.map((subject) => (
                <option key={subject.id} value={subject.id}>
                  {subject.name}
                </option>
              ))}
            </select>

            <select
              aria-label="Detection lecture"
              className="rounded-md border px-2 py-1 text-sm"
              value={detectLectureId}
              onChange={(event) => setDetectLectureId(event.target.value)}
              disabled={!detectSubjectId}
            >
              <option value="">All lectures</option>
              {lectures.map((lecture) => (
                <option key={lecture.id} value={lecture.id}>
                  {lecture.title}
                </option>
              ))}
            </select>

            <Button
              size="sm"
              onClick={() => void handleDetect()}
              disabled={detectMutation.isPending}
            >
              {detectMutation.isPending ? (
                <>
                  <Loader2 className="mr-2 size-4 animate-spin" />
                  Detecting…
                </>
              ) : (
                'Detect gaps'
              )}
            </Button>
          </div>
        </div>

        {detectMutation.isError ? (
          <FormAlert tone="error">
            <p>{getLearningGapErrorMessage(detectMutation.error)}</p>
          </FormAlert>
        ) : null}

        {detectionResult ? (
          <FormAlert tone="info">
            <p>
              Detection complete. {detectionResult.length} topic
              {detectionResult.length === 1 ? '' : 's'} returned by the server.
            </p>
          </FormAlert>
        ) : null}
      </Card>

      {gapsQuery.isLoading ? (
        <div className="grid gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-40 w-full" />
          ))}
        </div>
      ) : gapsQuery.isError ? (
        <FormAlert tone="error">
          <p>{getLearningGapErrorMessage(gapsQuery.error)}</p>
        </FormAlert>
      ) : items.length === 0 ? (
        <Card className="p-6 text-center">
          <Target className="mx-auto size-8 text-muted-foreground" />
          <h2 className="mt-3 text-sm font-semibold">No learning gaps yet</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Run detection after completing quiz or flashcard activity.
          </p>
        </Card>
      ) : (
        <>
          <div className="grid gap-4 md:grid-cols-2">
            {items.map((gap) => (
              <LearningGapCard
                key={gap.topic_key}
                gap={gap}
                subjectName={gap.subject_id ? subjectNameById.get(gap.subject_id) : undefined}
              />
            ))}
          </div>

          {total > limit ? (
            <nav
              aria-label="Learning gaps pagination"
              className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <p className="text-xs tabular-nums text-muted-foreground">
                Showing {Math.min(offset + 1, total)}–
                {Math.min(offset + items.length, total)} of {total}
              </p>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => goToOffset(Math.max(0, offset - limit))}
                  disabled={offset === 0 || gapsQuery.isFetching}
                >
                  <ChevronLeft className="size-4" />
                  Previous
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => goToOffset(offset + limit)}
                  disabled={offset + limit >= total || gapsQuery.isFetching}
                >
                  Next
                  <ChevronRight className="size-4" />
                </Button>
              </div>
            </nav>
          ) : null}
        </>
      )}
    </div>
  );
}

function LearningGapCard({
  gap,
  subjectName,
}: {
  gap: LearningGap;
  subjectName?: string;
}) {
  const lectureId = lectureIdFromTopicKey(gap.topic_key);
  const weakReason = gap.weak_reason;

  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate text-base font-semibold">
            {gap.topic_name}
          </h3>
          <p className="text-xs text-muted-foreground">
            {subjectName ?? (gap.subject_id ? 'Subject' : 'No subject')}
          </p>
        </div>
        <span
          className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-medium ${learningGapClassificationColor(
            gap.classification,
          )}`}
        >
          {classificationLabel(gap.classification)}
        </span>
      </div>

      <dl className="mt-4 grid gap-2 text-sm">
        <div className="flex justify-between gap-4">
          <dt className="text-muted-foreground">Mastery score</dt>
          <dd className="font-medium tabular-nums">
            {gap.mastery_score.toFixed(3)} ({masteryPercent(gap.mastery_score)})
          </dd>
        </div>
        <div className="flex justify-between gap-4">
          <dt className="text-muted-foreground">Evidence</dt>
          <dd className="font-medium tabular-nums">
            {gap.evidence_count} total
            {gap.quiz_evidence_count !== null ||
            gap.flashcard_evidence_count !== null
              ? ` (${gap.quiz_evidence_count ?? 0} quiz, ${gap.flashcard_evidence_count ?? 0} flashcard)`
              : ''}
          </dd>
        </div>
        <div className="flex justify-between gap-4">
          <dt className="text-muted-foreground">Last assessed</dt>
          <dd className="font-medium">{formatAssessed(gap.last_assessed_at)}</dd>
        </div>
      </dl>

      {gap.classification === 'insufficient_evidence' ? (
        <p className="mt-3 text-xs leading-5 text-muted-foreground">
          More quiz or flashcard activity is needed before a reliable
          conclusion can be drawn.
        </p>
      ) : null}

      {weakReason ? (
        <p className="mt-3 text-xs leading-5 text-muted-foreground">
          Weak reason: {formatLearningGapWeakReason(weakReason)} ({weakReason})
        </p>
      ) : null}

      <div className="mt-4 flex flex-wrap gap-2">
        {gap.subject_id ? (
          <Link
            to={`/subjects/${gap.subject_id}/lectures`}
            className="text-xs font-medium text-primary underline"
          >
            Open subject
          </Link>
        ) : null}
        {lectureId ? (
          <Link
            to={`/lectures/${lectureId}`}
            className="text-xs font-medium text-primary underline"
          >
            Open lecture
          </Link>
        ) : null}
        {!gap.subject_id && !lectureId ? (
          <span className="text-xs text-muted-foreground">
            No navigation target returned.
          </span>
        ) : null}
      </div>
    </Card>
  );
}