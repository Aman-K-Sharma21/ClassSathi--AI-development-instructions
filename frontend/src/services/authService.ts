import { isApiError, type ApiError } from '@/lib/errors';
import { env } from '@/config/env';
import type {
  ApiSuccessResponse,
  AuthSessionData,
  LoginRequest,
  RefreshData,
  RegisterRequest,
  UserProfile,
} from '@/types/api';
import {
  apiClient,
  clearAccessToken,
  setAccessToken,
} from './apiClient';

const REFRESH_LOCK_NAME = 'classsathi-auth-refresh';

export type RefreshResult =
  | { status: 'refreshed'; accessToken: string; csrfToken: string }
  | { status: 'unauthenticated' }
  | { status: 'unavailable'; error: ApiError | null };

let refreshPromise: Promise<RefreshResult> | null = null;

const DEMO_USER: UserProfile = {
  id: '8b6c1cab-5f8e-4ab8-9d26-e659507c82c2',
  email: 'sam@example.edu',
  display_name: 'Sam (Demo Student)',
  timezone: 'Asia/Kolkata',
  created_at: '2026-12-24T10:00:00Z',
};

let demoUser: UserProfile = { ...DEMO_USER };

function makeDemoSession(overrides?: Partial<UserProfile>): AuthSessionData {
  demoUser = { ...DEMO_USER, ...overrides };
  return {
    user: demoUser,
    access_token: 'mock-in-memory-token-demo-only',
    csrf_token: 'mock-csrf-token-demo-only',
    token_type: 'bearer',
    expires_in: 900,
  };
}

/**
 * Backend contract: POST /auth/refresh returns 401 invalid_refresh_session
 * for a missing, expired, revoked or reused refresh session. That is the
 * only response that proves the session is no longer valid.
 */
export function isDefinitiveRefreshRejection(error: unknown): boolean {
  return (
    isApiError(error) &&
    error.status === 401 &&
    error.code === 'invalid_refresh_session'
  );
}

/**
 * Backend contract: private routes return 401 authentication_required or
 * 401 invalid_token when the access token or account cannot be accepted.
 */
export function isSessionRejection(error: unknown): boolean {
  return (
    isApiError(error) &&
    error.status === 401 &&
    (error.code === 'authentication_required' || error.code === 'invalid_token')
  );
}

export async function login(input: LoginRequest): Promise<AuthSessionData> {
  if (env.useMockData) {
    return makeDemoSession({ email: input.email.trim() });
  }

  const response = await apiClient.post<ApiSuccessResponse<AuthSessionData>>(
    '/auth/login',
    input,
    {
      auth: false,
      credentials: 'include',
      skipAuthRetry: true,
    },
  );

  return response.data;
}

export async function register(
  input: RegisterRequest,
): Promise<AuthSessionData> {
  if (env.useMockData) {
    return makeDemoSession({
      email: input.email.trim(),
      display_name: input.display_name.trim(),
      timezone: input.timezone?.trim() || 'UTC',
    });
  }

  const response = await apiClient.post<ApiSuccessResponse<AuthSessionData>>(
    '/auth/register',
    input,
    {
      auth: false,
      credentials: 'include',
      skipAuthRetry: true,
    },
  );

  return response.data;
}

async function performRefresh(): Promise<RefreshResult> {
  if (env.useMockData) {
    return {
      status: 'refreshed',
      accessToken: 'mock-in-memory-token-demo-only',
      csrfToken: 'mock-csrf-token-demo-only',
    };
  }

  try {
    const response = await apiClient.post<ApiSuccessResponse<RefreshData>>(
      '/auth/refresh',
      undefined,
      {
        auth: false,
        credentials: 'include',
        csrf: true,
        skipAuthRetry: true,
      },
    );

    setAccessToken(response.data.access_token);

    return {
      status: 'refreshed',
      accessToken: response.data.access_token,
      csrfToken: response.data.csrf_token,
    };
  } catch (error) {
    if (isDefinitiveRefreshRejection(error)) {
      clearAccessToken();
      return { status: 'unauthenticated' };
    }

    return {
      status: 'unavailable',
      error: isApiError(error) ? error : null,
    };
  }
}

async function refreshWithCrossTabLock(): Promise<RefreshResult> {
  const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined;

  if (locks && typeof locks.request === 'function') {
    try {
      // Web Locks serialises refresh requests across tabs of this origin.
      // No token or credential is stored; each tab reads the rotated cookie.
      return await locks.request(REFRESH_LOCK_NAME, () => performRefresh());
    } catch {
      // If the lock API is blocked, use the single-tab request path.
      return performRefresh();
    }
  }

  return performRefresh();
}

/**
 * Rotate the refresh session with the HttpOnly cookie and CSRF header.
 * Concurrent callers share one request within a tab, and tabs of the same
 * origin take turns with the Web Locks API when it is available.
 */
export function refreshSession(): Promise<RefreshResult> {
  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = refreshWithCrossTabLock().finally(() => {
    refreshPromise = null;
  });

  return refreshPromise;
}

export async function logout(): Promise<void> {
  if (env.useMockData) {
    clearAccessToken();
    return;
  }

  await apiClient.post<void>('/auth/logout', undefined, {
    auth: false,
    credentials: 'include',
    csrf: true,
    skipAuthRetry: true,
  });
}

export async function getCurrentUser(options?: {
  skipAuthRetry?: boolean;
}): Promise<UserProfile> {
  if (env.useMockData) {
    return { ...demoUser };
  }

  const response = await apiClient.get<ApiSuccessResponse<UserProfile>>(
    '/auth/me',
    { skipAuthRetry: options?.skipAuthRetry },
  );

  return response.data;
}
