import { Navigate, createBrowserRouter } from 'react-router-dom';
import { AppShell, ProtectedRoute } from '../components/layout';
import { LoginPage } from '../features/auth/pages/LoginPage';
import { RegisterPage } from '../features/auth/pages/RegisterPage';
import { DashboardPage } from '../features/dashboard/pages/DashboardPage';
import { ProfilePage } from '../features/profile/pages/ProfilePage';
import { SubjectsPage } from '../features/subjects/pages/SubjectsPage';
import { SubjectLecturesPage } from '../features/lectures/pages/SubjectLecturesPage';
import { LecturesPage } from '../features/lectures/pages/LecturesPage';
import { LectureWorkspacePage } from '../features/lectures/pages/LectureWorkspacePage';
import { NotesPage } from '../features/notes/pages/NotesPage';
import { TutorPage } from '../features/tutor/pages/TutorPage';
import { QuizzesPage } from '../features/quizzes/pages/QuizzesPage';
import { QuizGeneratePage } from '../features/quizzes/pages/QuizGeneratePage';
import { QuizDetailPage } from '../features/quizzes/pages/QuizDetailPage';
import { QuizAttemptPage } from '../features/quizzes/pages/QuizAttemptPage';
import { FlashcardsPage } from '../features/flashcards/pages/FlashcardsPage';
import { FlashcardDetailPage } from '../features/flashcards/pages/FlashcardDetailPage';
import { FlashcardStudyPage } from '../features/flashcards/pages/FlashcardStudyPage';
import { LearningGapsPage } from '../features/learning-gaps/pages/LearningGapsPage';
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
          { path: '/dashboard', element: <DashboardPage /> },
          { path: '/profile', element: <ProfilePage /> },

          { path: '/subjects', element: <SubjectsPage /> },
          {
            path: '/subjects/:subjectId/lectures',
            element: <SubjectLecturesPage />,
          },
          { path: '/lectures', element: <LecturesPage /> },
          { path: '/lectures/:lectureId', element: <LectureWorkspacePage /> },
          { path: '/lectures/:lectureId/notes', element: <NotesPage /> },

          { path: '/tutor', element: <TutorPage /> },

          { path: '/quizzes', element: <QuizzesPage /> },
          { path: '/quizzes/generate', element: <QuizGeneratePage /> },
          { path: '/quizzes/:quizId', element: <QuizDetailPage /> },
          {
            path: '/quizzes/:quizId/attempts/:attemptId',
            element: <QuizAttemptPage />,
          },

          { path: '/flashcards', element: <FlashcardsPage /> },
          { path: '/flashcards/study', element: <FlashcardStudyPage /> },
          {
            path: '/flashcards/:flashcardId',
            element: <FlashcardDetailPage />,
          },

          { path: '/learning-gaps', element: <LearningGapsPage /> },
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
