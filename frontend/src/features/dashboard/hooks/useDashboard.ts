import { useQueries } from '@tanstack/react-query';
import { useAnalyticsOverviewQuery } from '@/features/analytics/hooks/useAnalytics';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useRevisionPlanQuery, useRevisionPlansQuery } from '@/features/revision/hooks/useRevision';
import { listLectures } from '@/features/lectures/services/lectureService';
import { lectureKeys } from '@/features/lectures/hooks/useLectures';
import type { Lecture } from '@/features/lectures/types';

const SUBJECT_LIMIT = 100;
const LECTURE_LIMIT = 20;

export function useDashboardData() {
  const subjectsQuery = useSubjectsQuery({ limit: SUBJECT_LIMIT, offset: 0 });
  const subjects = subjectsQuery.data?.items ?? [];

  const analyticsQuery = useAnalyticsOverviewQuery({ periodDays: 30 });

  const revisionPlansQuery = useRevisionPlansQuery({
    status: 'active',
    limit: 5,
    offset: 0,
  });
  const firstActivePlanId = revisionPlansQuery.data?.items[0]?.id ?? '';
  const firstPlanQuery = useRevisionPlanQuery(firstActivePlanId, Boolean(firstActivePlanId));

  const lectureQueries = useQueries({
    queries: subjects.slice(0, 5).map((subject) => ({
      queryKey: lectureKeys.list(subject.id, { limit: LECTURE_LIMIT, offset: 0 }),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        listLectures(subject.id, { limit: LECTURE_LIMIT, offset: 0 }, signal),
      staleTime: 60_000,
    })),
  });

  const lectures: Lecture[] = lectureQueries
    .flatMap((query) => query.data?.items ?? [])
    .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1))
    .slice(0, 6);

  const lecturesLoading = lectureQueries.some((query) => query.isLoading);
  const lecturesError = lectureQueries.find((query) => query.isError)?.error ?? null;

  return {
    subjectsQuery,
    subjects,
    analyticsQuery,
    revisionPlansQuery,
    firstPlanQuery,
    lectures,
    lecturesLoading,
    lecturesError,
  };
}