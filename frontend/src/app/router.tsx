import { Navigate, createBrowserRouter } from 'react-router-dom';
import { AppShell, ProtectedRoute } from '../components/layout';
import { LoginPage } from '../features/auth/pages/LoginPage';
import { RegisterPage } from '../features/auth/pages/RegisterPage';
import { DashboardPage } from '../features/dashboard/pages/DashboardPage';
import { ProfilePage } from '../features/profile/pages/ProfilePage';
import { SubjectsPage } from '../features/subjects/pages/SubjectsPage';
import { LecturesPage } from '../features/lectures/pages/LecturesPage';
import { LectureDetailsPage } from '../features/lectures/pages/LectureDetailsPage';
import { NotesPage } from '../features/notes/pages/NotesPage';
import { TutorPage } from '../features/tutor/pages/TutorPage';
import { QuizzesPage } from '../features/quizzes/pages/QuizzesPage';
import { QuizAttemptPage } from '../features/quizzes/pages/QuizAttemptPage';
import { QuizResultPage } from '../features/quizzes/pages/QuizResultPage';
import { FlashcardsPage } from '../features/flashcards/pages/FlashcardsPage';
import { RevisionPage } from '../features/revision/pages/RevisionPage';
import { AnalyticsPage } from '../features/analytics/pages/AnalyticsPage';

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

          // Teammate 2 routes (subjects, lectures, notes)
          { path: '/subjects', element: <SubjectsPage /> },
          { path: '/subjects/:subjectId/lectures', element: <LecturesPage /> },
          { path: '/lectures/:lectureId', element: <LectureDetailsPage /> },
          { path: '/lectures/:lectureId/notes', element: <NotesPage /> },

          // Teammate 3 routes (tutor, quizzes, flashcards, revision, analytics)
          { path: '/tutor', element: <TutorPage /> },
          { path: '/quizzes', element: <QuizzesPage /> },
          { path: '/quizzes/:quizId/attempt', element: <QuizAttemptPage /> },
          { path: '/quiz-attempts/:attemptId/result', element: <QuizResultPage /> },
          { path: '/flashcards', element: <FlashcardsPage /> },
          { path: '/revision', element: <RevisionPage /> },
          { path: '/analytics', element: <AnalyticsPage /> },
        ],
      },
    ],
  },
  {
    path: '*',
    element: <Navigate to="/dashboard" replace />,
  },
]);
