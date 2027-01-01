import { Link } from 'react-router-dom';
import { Card, PageHeader } from '../../../components/shared';
import { env } from '../../../config/env';
import { useAuth } from '../../../context/AuthContext';
import { useAnalyticsOverviewQuery } from '../../analytics/hooks/useAnalytics';
import { useSubjectsQuery } from '../../subjects/hooks/useSubjects';
import { useQueries } from '@tanstack/react-query';
import { listLectures } from '../../lectures/services/lectureService';
import { lectureKeys } from '../../lectures/hooks/useLectures';
import type { Lecture } from '../../lectures/types';

interface QuickDestination {
  title: string;
  description: string;
  to: string;
}

const FEATURE_DESTINATIONS: QuickDestination[] = [
  {
    title: 'Subjects & Lectures',
    description: 'Manage subjects, upload lecture audio, and read transcripts and notes.',
    to: '/subjects',
  },
  {
    title: 'AI Tutor',
    description: 'Ask grounded questions scoped to a selected subject.',
    to: '/tutor',
  },
  {
    title: 'Quizzes',
    description: 'Start quiz attempts and review backend-scored results.',
    to: '/quizzes',
  },
  {
    title: 'Flashcards',
    description: 'Review generated flashcards that are due today.',
    to: '/flashcards',
  },
  {
    title: 'Revision Planner',
    description: 'Track scheduled tasks tied to weak topics.',
    to: '/revision',
  },
  {
    title: 'Analytics',
    description: 'Review study trends across quizzes, flashcards, revision, and learning gaps.',
    to: '/analytics',
  },
  {
    title: 'Learning Gaps',
    description: 'Review topics that need more practice.',
    to: '/learning-gaps',
  },
];

export function DashboardPage() {
  const { user } = useAuth();
  const displayName = user?.display_name ?? 'Student';

  const subjectsQuery = useSubjectsQuery({ limit: 100, offset: 0 });
  const analyticsQuery = useAnalyticsOverviewQuery({ periodDays: 30 });
  const subjects = subjectsQuery.data?.items ?? [];

  const lectureQueries = useQueries({
    queries: subjects.slice(0, 5).map((subject) => ({
      queryKey: lectureKeys.list(subject.id, { limit: 20, offset: 0 }),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        listLectures(subject.id, { limit: 20, offset: 0 }, signal),
      staleTime: 60_000,
    })),
  });

  const lectures: Lecture[] = lectureQueries
    .flatMap((query) => query.data?.items ?? [])
    .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1))
    .slice(0, 6);

  const analytics = analyticsQuery.data;
  const overviewStats = analytics
    ? [
        {
          label: 'Quiz accuracy',
          value:
            analytics.overall.quizzes.accuracy_percentage === null
              ? '—'
              : `${Math.round(analytics.overall.quizzes.accuracy_percentage)}%`,
        },
        {
          label: 'Quiz attempts',
          value: String(analytics.overall.quizzes.submitted_attempts),
        },
        {
          label: 'Flashcard reviews',
          value: String(analytics.overall.flashcards.total_reviews),
        },
        {
          label: 'Revision completion',
          value:
            analytics.overall.revision.completion_percentage === null
              ? '—'
              : `${Math.round(analytics.overall.revision.completion_percentage)}%`,
        },
      ]
    : [];

  return (
    <div>
      <PageHeader
        title={`Welcome, ${displayName}`}
        description="Your ClassSathi study overview and navigation hub."
        actions={
          env.useMockData ? <span className="demo-badge">Mock Overview</span> : undefined
        }
      />

      {subjectsQuery.isPending ? (
        <Card>
          <p className="cs-section-description">Loading your subjects…</p>
        </Card>
      ) : subjectsQuery.isError ? (
        <Card>
          <p className="cs-section-description">
            Could not load your subjects right now.
          </p>
          <button
            type="button"
            className="cs-btn cs-btn--secondary"
            onClick={() => void subjectsQuery.refetch()}
          >
            Try again
          </button>
        </Card>
      ) : subjects.length === 0 ? (
        <section aria-label="Getting started" className="cs-card">
          <h2 className="cs-section-title">Getting started</h2>
          <p className="cs-section-description">
            Create your first subject to begin.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link to="/subjects" className="cs-btn cs-btn--primary">
              Start with a subject
            </Link>
            <Link to="/subjects" className="cs-btn cs-btn--secondary">
              Create a subject
            </Link>
          </div>
        </section>
      ) : (
        <div className="space-y-7">
          <section aria-label="Subjects">
            <div className="cs-section-header">
              <h2 className="cs-section-title">Your subjects</h2>
              <Link to="/subjects" className="cs-btn cs-btn--secondary">
                View all subjects
              </Link>
            </div>
            <div className="cs-grid cs-grid--cols-3">
              {subjects.slice(0, 6).map((subject) => (
                <Card key={subject.id}>
                  <h3 className="text-base font-semibold text-foreground">
                    {subject.name}
                  </h3>
                  {subject.description ? (
                    <p className="cs-section-description">{subject.description}</p>
                  ) : null}
                  <Link
                    to={`/subjects/${subject.id}/lectures`}
                    className="cs-btn cs-btn--secondary"
                  >
                    Open lectures
                  </Link>
                </Card>
              ))}
            </div>
          </section>

          <section aria-label="Recent lectures">
            <div className="cs-section-header">
              <h2 className="cs-section-title">Recent lectures</h2>
            </div>
            {lectures.length === 0 ? (
              <Card>
                <p className="cs-section-description">
                  No lectures yet. Open a subject to add your first lecture.
                </p>
              </Card>
            ) : (
              <div className="cs-grid cs-grid--cols-2">
                {lectures.map((lecture) => (
                  <Card key={lecture.id}>
                    <Link
                      to={`/lectures/${lecture.id}`}
                      className="text-base font-semibold text-foreground"
                    >
                      {lecture.title}
                    </Link>
                    <p className="cs-section-description">
                      Processing status: {lecture.processing_status}
                    </p>
                  </Card>
                ))}
              </div>
            )}
          </section>

          <section aria-label="Learning overview">
            <div className="cs-section-header">
              <h2 className="cs-section-title">Learning overview</h2>
            </div>
            {analyticsQuery.isError ? (
              <Card>
                <p className="cs-section-description">
                  Could not load learning overview right now. Your subjects and
                  lectures are still available.
                </p>
              </Card>
            ) : analyticsQuery.isLoading ? (
              <Card>
                <p className="cs-section-description">Loading learning overview…</p>
              </Card>
            ) : (
              <div className="cs-grid cs-grid--cols-4">
                {overviewStats.map((stat) => (
                  <Card key={stat.label}>
                    <div className="cs-stat-label">{stat.label}</div>
                    <div className="cs-stat-value">{stat.value}</div>
                  </Card>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      <div className="cs-section-header">
        <h2 className="cs-section-title">Explore ClassSathi</h2>
      </div>
      <section className="cs-grid cs-grid--cols-3" aria-label="Feature shortcuts">
        {FEATURE_DESTINATIONS.map((item) => (
          <Link key={item.to} to={item.to} className="cs-quick-link">
            <div className="cs-quick-link__header">
              <span className="cs-quick-link__title">{item.title}</span>
            </div>
            <span className="cs-quick-link__desc">{item.description}</span>
          </Link>
        ))}
      </section>
    </div>
  );
}
