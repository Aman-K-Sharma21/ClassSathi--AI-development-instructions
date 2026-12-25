import { Link, Navigate, createBrowserRouter } from 'react-router-dom';
import { AppShell, ProtectedRoute } from '../components/layout';
import { Card, EmptyState, PageHeader } from '../components/shared';
import { LoginPage } from '../features/auth/pages/LoginPage';
import { RegisterPage } from '../features/auth/pages/RegisterPage';
import { DashboardPage } from '../features/dashboard/pages/DashboardPage';
import { ProfilePage } from '../features/profile/pages/ProfilePage';

interface FeaturePlaceholderProps {
  title: string;
  owner: 'Teammate 2' | 'Teammate 3';
  expectedExport: string;
  expectedFolder: string;
  routePath: string;
}

/**
 * Placeholder route view for feature pages owned by Teammates 2 and 3.
 * Replace each placeholder with the merged page export during integration.
 */
function FeaturePlaceholder({
  title,
  owner,
  expectedExport,
  expectedFolder,
  routePath,
}: FeaturePlaceholderProps) {
  return (
    <div>
      <PageHeader
        title={title}
        description={`Placeholder route owned by ${owner}.`}
      />
      <Card>
        <EmptyState
          title={`${title} coming soon`}
          message={`This route (${routePath}) is reserved for ${owner}. Once ${expectedExport} is merged under ${expectedFolder}, Teammate 1 will connect it here in src/app/router.tsx.`}
          action={
            <Link to="/dashboard" className="cs-btn cs-btn--secondary cs-btn--md">
              Back to dashboard
            </Link>
          }
        />
      </Card>
    </div>
  );
}

export const router = createBrowserRouter([
  {
    path: '/',
    element: <Navigate to="/dashboard" replace />,
  },
  {
    path: '/login',
    element: <LoginPage />,
  },
  {
    path: '/register',
    element: <RegisterPage />,
  },
  {
    element: <ProtectedRoute />,
    children: [
      {
        element: <AppShell />,
        children: [
          // Teammate 1 routes
          { path: '/dashboard', element: <DashboardPage /> },
          { path: '/profile', element: <ProfilePage /> },

          // Teammate 2 placeholder routes (subjects, lectures, notes)
          {
            path: '/subjects',
            element: (
              <FeaturePlaceholder
                title="Subjects"
                owner="Teammate 2"
                expectedExport="SubjectsPage"
                expectedFolder="src/features/subjects/pages/SubjectsPage.tsx"
                routePath="/subjects"
              />
            ),
          },
          {
            path: '/subjects/:subjectId/lectures',
            element: (
              <FeaturePlaceholder
                title="Lectures"
                owner="Teammate 2"
                expectedExport="LecturesPage"
                expectedFolder="src/features/lectures/pages/LecturesPage.tsx"
                routePath="/subjects/:subjectId/lectures"
              />
            ),
          },
          {
            path: '/lectures/:lectureId',
            element: (
              <FeaturePlaceholder
                title="Lecture Details"
                owner="Teammate 2"
                expectedExport="LectureDetailsPage"
                expectedFolder="src/features/lectures/pages/LectureDetailsPage.tsx"
                routePath="/lectures/:lectureId"
              />
            ),
          },
          {
            path: '/lectures/:lectureId/notes',
            element: (
              <FeaturePlaceholder
                title="Lecture Notes"
                owner="Teammate 2"
                expectedExport="NotesPage"
                expectedFolder="src/features/notes/pages/NotesPage.tsx"
                routePath="/lectures/:lectureId/notes"
              />
            ),
          },

          // Teammate 3 placeholder routes (tutor, quizzes, flashcards, revision, analytics)
          {
            path: '/tutor',
            element: (
              <FeaturePlaceholder
                title="AI Tutor"
                owner="Teammate 3"
                expectedExport="TutorPage"
                expectedFolder="src/features/tutor/pages/TutorPage.tsx"
                routePath="/tutor"
              />
            ),
          },
          {
            path: '/quizzes',
            element: (
              <FeaturePlaceholder
                title="Quizzes"
                owner="Teammate 3"
                expectedExport="QuizzesPage"
                expectedFolder="src/features/quizzes/pages/QuizzesPage.tsx"
                routePath="/quizzes"
              />
            ),
          },
          {
            path: '/quizzes/:quizId/attempt',
            element: (
              <FeaturePlaceholder
                title="Quiz Attempt"
                owner="Teammate 3"
                expectedExport="QuizAttemptPage"
                expectedFolder="src/features/quizzes/pages/QuizAttemptPage.tsx"
                routePath="/quizzes/:quizId/attempt"
              />
            ),
          },
          {
            path: '/quiz-attempts/:attemptId/result',
            element: (
              <FeaturePlaceholder
                title="Quiz Results"
                owner="Teammate 3"
                expectedExport="QuizResultPage"
                expectedFolder="src/features/quizzes/pages/QuizResultPage.tsx"
                routePath="/quiz-attempts/:attemptId/result"
              />
            ),
          },
          {
            path: '/flashcards',
            element: (
              <FeaturePlaceholder
                title="Flashcards"
                owner="Teammate 3"
                expectedExport="FlashcardsPage"
                expectedFolder="src/features/flashcards/pages/FlashcardsPage.tsx"
                routePath="/flashcards"
              />
            ),
          },
          {
            path: '/revision',
            element: (
              <FeaturePlaceholder
                title="Revision Planner"
                owner="Teammate 3"
                expectedExport="RevisionPage"
                expectedFolder="src/features/revision/pages/RevisionPage.tsx"
                routePath="/revision"
              />
            ),
          },
          {
            path: '/analytics',
            element: (
              <FeaturePlaceholder
                title="Analytics"
                owner="Teammate 3"
                expectedExport="AnalyticsPage"
                expectedFolder="src/features/analytics/pages/AnalyticsPage.tsx"
                routePath="/analytics"
              />
            ),
          },
        ],
      },
    ],
  },
  {
    path: '*',
    element: <Navigate to="/dashboard" replace />,
  },
]);
