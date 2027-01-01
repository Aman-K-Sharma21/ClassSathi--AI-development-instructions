import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  activityChartData,
  gapDistributionChartData,
  hasActivity,
  subjectComparisonChartData,
} from '../lib/analytics';
import type { LearningAnalytics } from '../types';

const GAP_COLORS = ['#ef4444', '#f59e0b', '#22c55e', '#94a3b8'];

export function AnalyticsCharts({ data }: { data: LearningAnalytics }) {
  const activityData = activityChartData(data.activity_timeline);
  const gapData = gapDistributionChartData(data.learning_gaps);
  const subjectData = subjectComparisonChartData(data.subjects);

  return (
    <>
      <section className="grid gap-4 xl:grid-cols-2">
        <CardBlock title="Quiz and flashcard activity" description="Daily quiz attempts and flashcard reviews in the selected period.">
          {hasActivity(data.activity_timeline) ? (
            <ResponsiveContainer width="100%" height={280}>
              <LineChart data={activityData}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Line type="monotone" dataKey="quizzes" stroke="#4f46e5" strokeWidth={2} />
                <Line type="monotone" dataKey="flashcards" stroke="#14b8a6" strokeWidth={2} />
                <Line type="monotone" dataKey="revision" stroke="#f59e0b" strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          ) : (
            <EmptyChart text="No study activity was recorded in this period." />
          )}
        </CardBlock>

        <CardBlock title="Learning-gap distribution" description="Topic classifications from stored learning-gap data.">
          {data.learning_gaps.total_topics > 0 && gapData.length > 0 ? (
            <ResponsiveContainer width="100%" height={280}>
              <PieChart>
                <Pie
                  data={gapData}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  outerRadius={90}
                  stroke="none"
                  isAnimationActive={false}
                >
                  {gapData.map((entry, index) => (
                    <Cell key={entry.name} fill={GAP_COLORS[index % GAP_COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip />
                <Legend />
              </PieChart>
            </ResponsiveContainer>
          ) : (
            <EmptyChart text="No learning-gap topics are available yet." />
          )}
        </CardBlock>
      </section>

      <section className="grid gap-4 xl:grid-cols-2">
        <CardBlock title="Flashcard ratings" description="Review ratings recorded in the selected period.">
          {data.overall.flashcards.total_reviews > 0 ? (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart
                data={[
                  { name: 'Again', value: data.overall.flashcards.rating_counts.again },
                  { name: 'Hard', value: data.overall.flashcards.rating_counts.hard },
                  { name: 'Good', value: data.overall.flashcards.rating_counts.good },
                  { name: 'Easy', value: data.overall.flashcards.rating_counts.easy },
                ]}
              >
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="value" fill="#4f46e5" />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyChart text="No flashcard reviews were recorded in this period." />
          )}
        </CardBlock>

        <CardBlock title="Revision tasks" description="Revision progress across the selected period.">
          {data.overall.revision.total_tasks > 0 ? (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart
                data={[
                  { name: 'Completed', value: data.overall.revision.completed_tasks },
                  { name: 'Pending', value: data.overall.revision.pending_tasks },
                  { name: 'Skipped', value: data.overall.revision.skipped_tasks },
                ]}
              >
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="value" fill="#14b8a6" />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyChart text="No revision tasks are available in this period." />
          )}
        </CardBlock>
      </section>

      <section>
        <CardBlock title="Subject comparison" description="Quiz accuracy and revision completion by subject.">
          {subjectData.length > 0 ? (
            <ResponsiveContainer width="100%" height={300}>
              <BarChart data={subjectData}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="accuracy" name="Quiz accuracy %" fill="#4f46e5" />
                <Bar dataKey="completion" name="Revision completion %" fill="#14b8a6" />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyChart text="No subject analytics are available yet." />
          )}
        </CardBlock>
      </section>
    </>
  );
}

function CardBlock({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-2xl border border-border bg-card p-4">
      <h3 className="text-base font-semibold">{title}</h3>
      <p className="mt-1 text-xs text-muted-foreground">{description}</p>
      <div className="mt-4">{children}</div>
    </div>
  );
}

function EmptyChart({ text }: { text: string }) {
  return (
    <div className="flex h-[220px] items-center justify-center rounded-lg border border-dashed text-sm text-muted-foreground">
      {text}
    </div>
  );
}