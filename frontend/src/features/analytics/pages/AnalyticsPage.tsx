import { Suspense, lazy } from 'react';
import { useSearchParams } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
const AnalyticsCharts = lazy(() =>
  import('../components/AnalyticsCharts').then((module) => ({
    default: module.AnalyticsCharts,
  })),
);
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useAnalyticsOverviewQuery } from '../hooks/useAnalytics';
import {
  ANALYTICS_PERIODS,
  formatPercent,
  getAnalyticsErrorMessage,
} from '../lib/analytics';

const SUBJECT_LIMIT = 100;

export function AnalyticsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const periodParam = Number(searchParams.get('period') ?? '30');
  const periodDays = ANALYTICS_PERIODS.includes(periodParam as 7 | 30 | 90)
    ? (periodParam as 7 | 30 | 90)
    : 30;
  const subjectId = searchParams.get('subjectId') ?? '';



  const subjectsQuery = useSubjectsQuery({ limit: SUBJECT_LIMIT, offset: 0 });
  const subjects = subjectsQuery.data?.items ?? [];

  const analyticsQuery = useAnalyticsOverviewQuery({
    periodDays,
    subjectId: subjectId || undefined,
  });

  const data = analyticsQuery.data;

  function updateParams(patch: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(patch)) {
      if (value === null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setSearchParams(next, { replace: true });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Analytics"
        description="Understand your study activity with quiz accuracy, flashcard reviews, revision progress, and learning gaps."
      />

      <Card className="p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
          <div className="flex flex-wrap gap-2">
            {ANALYTICS_PERIODS.map((period) => (
              <Button
                key={period}
                size="sm"
                variant={periodDays === period ? 'default' : 'outline'}
                onClick={() => updateParams({ period: String(period) })}
              >
                {period} days
              </Button>
            ))}
          </div>

          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <div>
              <label className="text-xs text-muted-foreground" htmlFor="analytics-subject">
                Subject
              </label>
              <select
                id="analytics-subject"
                className="mt-1 w-full rounded-md border px-2 py-1 text-sm sm:w-56"
                value={subjectId}
                onChange={(event) =>
                  updateParams({ subjectId: event.target.value || null })
                }
              >
                <option value="">All subjects</option>
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                  </option>
                ))}
              </select>
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={() => void analyticsQuery.refetch()}
              disabled={analyticsQuery.isFetching}
            >
              <RefreshCw className="mr-2 size-4" />
              Refresh
            </Button>
          </div>
        </div>
      </Card>

      {analyticsQuery.isLoading ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Skeleton key={index} className="h-32 w-full" />
          ))}
        </div>
      ) : analyticsQuery.isError ? (
        <FormAlert tone="error">
          <p>{getAnalyticsErrorMessage(analyticsQuery.error)}</p>
        </FormAlert>
      ) : data ? (
        <>
          <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <MetricCard
              title="Quiz accuracy"
              value={formatPercent(data.overall.quizzes.accuracy_percentage)}
              detail={`${data.overall.quizzes.correct_answers}/${data.overall.quizzes.graded_questions} correct`}
            />
            <MetricCard
              title="Quiz attempts"
              value={String(data.overall.quizzes.submitted_attempts)}
              detail={`Average ${formatPercent(data.overall.quizzes.average_quiz_percentage)}`}
            />
            <MetricCard
              title="Flashcard reviews"
              value={String(data.overall.flashcards.total_reviews)}
              detail={`${data.overall.flashcards.due_flashcards} due, ${data.overall.flashcards.overdue_flashcards} overdue`}
            />
            <MetricCard
              title="Revision completion"
              value={formatPercent(data.overall.revision.completion_percentage)}
              detail={`${data.overall.revision.completed_tasks}/${data.overall.revision.total_tasks} tasks`}
            />
          </section>

          <Suspense fallback={<div className="text-sm text-muted-foreground">Loading charts...</div>}>
            <AnalyticsCharts data={data} />
          </Suspense>

          {analyticsQuery.isFetching ? (
            <p className="text-xs text-muted-foreground">Refreshing analytics…</p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function MetricCard({
  title,
  value,
  detail,
}: {
  title: string;
  value: string;
  detail: string;
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground">
          {title}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-2xl font-semibold">{value}</p>
        <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
      </CardContent>
    </Card>
  );
}