import { Link } from 'react-router-dom';
import { Card, PageHeader } from '../../../components/shared';
import { env } from '../../../config/env';
import { useAuth } from '../../../context/AuthContext';

interface QuickDestination {
  title: string;
  description: string;
  to: string;
  owner: string;
}

const MOCK_OVERVIEW_STATS = [
  { label: 'Subjects', value: '3', note: 'Mock demo count' },
  { label: 'Lectures ready', value: '6', note: 'Mock demo count' },
  { label: 'Due flashcards', value: '9', note: 'Mock demo count' },
  { label: 'Quiz attempts', value: '12', note: 'Mock demo count' },
] as const;

const FEATURE_DESTINATIONS: QuickDestination[] = [
  {
    title: 'Subjects & Lectures',
    description: 'Manage subjects, upload lecture audio, and read transcripts and notes.',
    to: '/subjects',
    owner: 'Teammate 2',
  },
  {
    title: 'AI Tutor',
    description: 'Ask grounded questions scoped to a selected subject.',
    to: '/tutor',
    owner: 'Teammate 3',
  },
  {
    title: 'Quizzes',
    description: 'Start quiz attempts and review backend-scored results.',
    to: '/quizzes',
    owner: 'Teammate 3',
  },
  {
    title: 'Flashcards',
    description: 'Review generated flashcards that are due today.',
    to: '/flashcards',
    owner: 'Teammate 3',
  },
  {
    title: 'Revision Planner',
    description: 'Track scheduled tasks tied to weak topics.',
    to: '/revision',
    owner: 'Teammate 3',
  },
  {
    title: 'Analytics',
    description: 'Inspect learning progress from GET /analytics/overview.',
    to: '/analytics',
    owner: 'Teammate 3',
  },
];

export function DashboardPage() {
  const { user } = useAuth();
  const displayName = user?.display_name ?? 'Student';

  return (
    <div>
      <PageHeader
        title={`Welcome back, ${displayName}`}
        description="Your ClassSathi study overview and navigation hub."
        actions={
          env.useMockData ? <span className="demo-badge">Mock Overview</span> : undefined
        }
      />

      <section aria-label="Study summary" className="cs-grid cs-grid--cols-4">
        {MOCK_OVERVIEW_STATS.map((stat) => (
          <Card key={stat.label}>
            <div className="cs-stat-label">{stat.label}</div>
            <div className="cs-stat-value">{env.useMockData ? stat.value : '—'}</div>
            <div className="cs-stat-note">
              {env.useMockData
                ? `${stat.note} (not live backend data)`
                : 'Connect GET /analytics/overview'}
            </div>
          </Card>
        ))}
      </section>

      <div className="cs-section-header">
        <h2 className="cs-section-title">Explore ClassSathi</h2>
      </div>
      <section className="cs-grid cs-grid--cols-3" aria-label="Feature shortcuts">
        {FEATURE_DESTINATIONS.map((item) => (
          <Link key={item.to} to={item.to} className="cs-quick-link">
            <div className="cs-quick-link__header">
              <span className="cs-quick-link__title">{item.title}</span>
              <span className="cs-nav__owner-tag">{item.owner}</span>
            </div>
            <span className="cs-quick-link__desc">{item.description}</span>
          </Link>
        ))}
      </section>
    </div>
  );
}
