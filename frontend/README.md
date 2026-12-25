# ClassSathi Frontend

Shared React + Vite + TypeScript frontend for ClassSathi.

## Quick start

```bash
cd frontend
cp .env.example .env   # On PowerShell: Copy-Item .env.example .env
npm install
npm run dev
```

### Scripts

- `npm run dev` — start the Vite dev server (default `http://localhost:5173`)
- `npm run typecheck` — run TypeScript type checking (`tsc --noEmit`)
- `npm run build` — typecheck and build production bundle to `dist/`
- `npm run preview` — preview the production build locally

## Environment variables

Defined in `.env.example` (never commit a real `.env` file):

| Variable | Default | Purpose |
| --- | --- | --- |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000/api/v1` | FastAPI backend base URL |
| `VITE_USE_MOCK_DATA` | `true` | Enables clearly labelled mock/demo mode |

Never put API keys, database URLs, or JWT signing secrets in frontend env files.

## Import contract for Teammates 2 and 3

### Shared API client & env config

```ts
import { env } from '../../../config/env';
import { apiClient, ApiError } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
  ISODateTime,
  ISODate,
} from '../../../types/common';
```

- Always use `apiClient.get/post/patch/put/delete`. Do not create duplicate HTTP clients.
- `ApiError` exposes `status`, `code`, `message`, `details`, `requestId`, `retryAfter`, and `getFieldErrors()`.
- Access tokens are kept **only in memory** inside `apiClient.ts` — never use `localStorage`.
- Match `docs/api-contract.md` (`snake_case` fields, UUID strings, UTC ISO-8601 timestamps ending in `Z`).

### Shared UI components

```ts
import {
  Button,
  Card,
  Input,
  LoadingState,
  ErrorState,
  EmptyState,
  PageHeader,
} from '../../../components/shared';
```

### Layout components

```ts
import { AppShell, Sidebar, Topbar, ProtectedRoute } from '../../../components/layout';
```

### Auth context

```ts
import { useAuth } from '../../../context/AuthContext';
```

## Reserved route placeholders

Do **not** edit `src/app/router.tsx` or `src/App.tsx`. Send Teammate 1 your exported page component name and desired route path after merging:

### Teammate 2 (`frontend-lectures-notes`)
- `/subjects` → `SubjectsPage`
- `/subjects/:subjectId/lectures` → `LecturesPage`
- `/lectures/:lectureId` → `LectureDetailsPage`
- `/lectures/:lectureId/notes` → `NotesPage`

### Teammate 3 (`frontend-learning`)
- `/tutor` → `TutorPage`
- `/quizzes` → `QuizzesPage`
- `/quizzes/:quizId/attempt` → `QuizAttemptPage`
- `/quiz-attempts/:attemptId/result` → `QuizResultPage`
- `/flashcards` → `FlashcardsPage`
- `/revision` → `RevisionPage`
- `/analytics` → `AnalyticsPage`

## Legacy entry file note

Legacy `frontend/index.htm` was not restored or edited. Vite uses `frontend/index.html`.
