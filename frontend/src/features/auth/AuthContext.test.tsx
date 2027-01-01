import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  apiClient,
  configureAuthHandlers,
  getAccessToken,
  setAccessToken,
  setCsrfToken,
  API_BASE_URL,
} from '@/services/apiClient';
import type { AuthSessionData, UserProfile } from '@/types/api';
import { AuthProvider, useAuth, type LogoutResult } from './AuthContext';

const session: AuthSessionData = {
  user: {
    id: '8b6c1cab-5f8e-4ab8-9d26-e659507c82c2',
    email: 'student@example.edu',
    display_name: 'Student',
    timezone: 'Asia/Kolkata',
  },
  access_token: 'test-access-token',
  token_type: 'bearer',
  expires_in: 900,
  csrf_token: 'test-csrf-token',
};

const profile: UserProfile = {
  ...session.user,
  created_at: '2026-12-24T10:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function errorResponse(status: number, code: string, message: string): Response {
  return jsonResponse(
    {
      error: {
        code,
        message,
        details: null,
        request_id: 'req_test',
      },
    },
    status,
  );
}

function refreshSuccess(): Response {
  return jsonResponse({
    data: {
      access_token: 'refreshed-access',
      token_type: 'bearer',
      expires_in: 900,
      csrf_token: 'refreshed-csrf',
    },
  });
}

function meSuccess(): Response {
  return jsonResponse({ data: profile });
}

function setCsrfCookie(value = 'csrf-cookie'): void {
  document.cookie = `classsathi_csrf=${value}; path=/`;
}

function clearCsrfCookie(): void {
  document.cookie = 'classsathi_csrf=; Max-Age=0; path=/';
}

function createWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <AuthProvider>{children}</AuthProvider>
      </QueryClientProvider>
    );
  };
}

function setupAuth() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  const view = renderHook(() => useAuth(), {
    wrapper: createWrapper(queryClient),
  });

  return { queryClient, ...view };
}

function storageContains(value: string): boolean {
  const stores = [localStorage, sessionStorage];

  return stores.some((store) =>
    Object.keys(store).some((key) => {
      const stored = store.getItem(key);
      return key.includes(value) || (stored?.includes(value) ?? false);
    }),
  );
}

afterEach(() => {
  configureAuthHandlers({ refresh: null, onUnauthorized: null });
  setAccessToken(null);
  setCsrfToken(null);
  clearCsrfCookie();
  localStorage.clear();
  sessionStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('session restoration', () => {
  it('restores a valid session from the refresh cookie', async () => {
    setCsrfCookie();
    const localSet = vi.spyOn(Storage.prototype, 'setItem');
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    expect(result.current.user).toEqual(profile);
    expect(result.current.authError).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    const refreshCall = fetchMock.mock.calls.find(([input]) =>
      String(input).endsWith('/auth/refresh'),
    );
    const meCall = fetchMock.mock.calls.find(([input]) =>
      String(input).endsWith('/auth/me'),
    );
    const refreshInit = refreshCall?.[1] as RequestInit;
    const meInit = meCall?.[1] as RequestInit;

    expect(refreshInit.credentials).toBe('include');
    expect(new Headers(refreshInit.headers).get('X-CSRF-Token')).toBe(
      'csrf-cookie',
    );
    expect(new Headers(meInit.headers).get('Authorization')).toBe(
      'Bearer refreshed-access',
    );

    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(localSet).not.toHaveBeenCalled();
    expect(storageContains('refreshed-access')).toBe(false);
  });

  it('shows login without a network request when no CSRF cookie exists', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    expect(result.current.user).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('treats 401 invalid_refresh_session as unauthenticated', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn().mockResolvedValue(
      errorResponse(
        401,
        'invalid_refresh_session',
        'A valid refresh session is required.',
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    expect(result.current.user).toBeNull();
    expect(result.current.authError).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBeNull();
  });

  it.each([
    [
      'a network outage',
      () => Promise.reject(new TypeError('Failed to fetch')),
      'Could not connect to the ClassSathi API',
    ],
    [
      'a server error',
      () =>
        Promise.resolve(
          errorResponse(500, 'internal_error', 'The request failed.'),
        ),
      'The ClassSathi API is having trouble right now',
    ],
    [
      'a CSRF failure',
      () =>
        Promise.resolve(
          errorResponse(403, 'csrf_failed', 'CSRF validation failed.'),
        ),
      'Your session could not be verified',
    ],
  ])(
    'shows a retry state during %s instead of signing out',
    async (_label, makeResult, expectedMessage) => {
      setCsrfCookie();
      vi.stubGlobal(
        'fetch',
        vi.fn().mockImplementation(() => makeResult()),
      );

      const { result } = setupAuth();

      await waitFor(() => {
        expect(result.current.status).toBe('unavailable');
      });

      expect(result.current.user).toBeNull();
      expect(result.current.authError).toContain(expectedMessage);
    },
  );

  it('recovers after a temporary outage when the user retries', async () => {
    setCsrfCookie();
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unavailable');
    });

    fetchMock.mockImplementation((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });

    act(() => {
      result.current.retrySessionRestore();
    });

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    expect(result.current.user).toEqual(profile);
    expect(result.current.authError).toBeNull();
  });

  it('shows a retry state when the profile call fails temporarily after refresh', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(
          errorResponse(500, 'internal_error', 'The request failed.'),
        );
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unavailable');
    });

    expect(result.current.user).toBeNull();
    expect(result.current.authError).toContain(
      'The ClassSathi API is having trouble right now',
    );
  });

  it('signs out when the profile call rejects the fresh access token', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(
          errorResponse(
            401,
            'invalid_token',
            'The access token is invalid or expired.',
          ),
        );
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    expect(result.current.user).toBeNull();
    expect(getAccessToken()).toBeNull();
  });
});

describe('login, registration and logout', () => {
  it('applies a login session and clears cached private data', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: session }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const { queryClient, result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    queryClient.setQueryData(['private', 'subjects'], ['cached']);

    let signedInUser = null;
    await act(async () => {
      signedInUser = await result.current.login({
        email: 'student@example.edu',
        password: 'a long password phrase',
      });
    });

    expect(signedInUser).toEqual(session.user);
    expect(result.current.status).toBe('authenticated');
    expect(result.current.user).toEqual(session.user);
    expect(queryClient.getQueryData(['private', 'subjects'])).toBeUndefined();
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(storageContains('test-access-token')).toBe(false);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE_URL}/auth/login`);
    expect(init.credentials).toBe('include');
  });

  it('applies a registration session', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(jsonResponse({ data: session }, 201));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    await act(async () => {
      await result.current.register({
        email: 'student@example.edu',
        password: 'a long password phrase',
        display_name: 'Student',
        timezone: 'Asia/Kolkata',
      });
    });

    expect(result.current.status).toBe('authenticated');
    expect(result.current.user).toEqual(session.user);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${API_BASE_URL}/auth/register`);
    expect(init.credentials).toBe('include');
  });

  it('keeps the user signed out when login is rejected', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(401, 'invalid_credentials', 'Invalid email or password.'),
        ),
    );
    const { result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    await act(async () => {
      await expect(
        result.current.login({
          email: 'student@example.edu',
          password: 'wrong password',
        }),
      ).rejects.toMatchObject({ code: 'invalid_credentials' });
    });

    expect(result.current.status).toBe('unauthenticated');
    expect(result.current.user).toBeNull();
    expect(getAccessToken()).toBeNull();
  });

  it('logs out and clears private query data', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      if (url.endsWith('/auth/logout')) {
        return Promise.resolve(new Response(null, { status: 204 }));
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);
    const { queryClient, result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    queryClient.setQueryData(['private', 'subjects'], ['cached']);

    let outcome: LogoutResult | null = null;
    await act(async () => {
      outcome = await result.current.logout();
    });

    expect(outcome).toEqual({ warning: null });
    expect(result.current.status).toBe('unauthenticated');
    expect(result.current.user).toBeNull();
    expect(getAccessToken()).toBeNull();
    expect(queryClient.getQueryData(['private', 'subjects'])).toBeUndefined();

    const logoutCall = fetchMock.mock.calls.find(([input]) =>
      String(input).endsWith('/auth/logout'),
    );
    const logoutInit = logoutCall?.[1] as RequestInit;
    expect(logoutInit.credentials).toBe('include');
    expect(new Headers(logoutInit.headers).get('X-CSRF-Token')).toBe(
      'csrf-cookie',
    );
  });

  it('clears local state and returns a warning when logout cannot reach the API', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      if (url.endsWith('/auth/logout')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);
    const { queryClient, result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    queryClient.setQueryData(['private', 'subjects'], ['cached']);

    const outcomes: LogoutResult[] = [];
    await act(async () => {
      outcomes.push(await result.current.logout());
    });

    expect(outcomes[0]?.warning).toContain('server session could not be ended');
    expect(result.current.status).toBe('unauthenticated');
    expect(result.current.user).toBeNull();
    expect(queryClient.getQueryData(['private', 'subjects'])).toBeUndefined();
  });
});

describe('private requests during an active session', () => {
  it('keeps the authenticated user when refresh fails temporarily', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);
    const { queryClient, result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    queryClient.setQueryData(['private', 'subjects'], ['cached']);

    fetchMock.mockImplementation((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/subjects')) {
        return Promise.resolve(
          errorResponse(
            401,
            'invalid_token',
            'The access token is invalid or expired.',
          ),
        );
      }

      if (url.endsWith('/auth/refresh')) {
        return Promise.reject(new TypeError('Failed to fetch'));
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });

    let caught: unknown = null;
    await act(async () => {
      try {
        await apiClient.get('/subjects');
      } catch (error) {
        caught = error;
      }
    });

    expect(caught).toMatchObject({ code: 'auth_unavailable' });
    expect(result.current.status).toBe('authenticated');
    expect(result.current.user).toEqual(profile);
    expect(getAccessToken()).toBe('refreshed-access');
    expect(queryClient.getQueryData(['private', 'subjects'])).toEqual([
      'cached',
    ]);
  });

  it('signs out when a private request confirms the session is invalid', async () => {
    setCsrfCookie();
    const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(meSuccess());
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);
    const { queryClient, result } = setupAuth();

    await waitFor(() => {
      expect(result.current.status).toBe('authenticated');
    });

    queryClient.setQueryData(['private', 'subjects'], ['cached']);

    fetchMock.mockImplementation((input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);

      if (url.endsWith('/subjects')) {
        return Promise.resolve(
          errorResponse(
            401,
            'invalid_token',
            'The access token is invalid or expired.',
          ),
        );
      }

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(
          errorResponse(
            401,
            'invalid_refresh_session',
            'A valid refresh session is required.',
          ),
        );
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });

    let caught: unknown = null;
    await act(async () => {
      try {
        await apiClient.get('/subjects');
      } catch (error) {
        caught = error;
      }
    });

    expect(caught).toMatchObject({ status: 401, code: 'invalid_token' });

    await waitFor(() => {
      expect(result.current.status).toBe('unauthenticated');
    });

    expect(result.current.user).toBeNull();
    expect(getAccessToken()).toBeNull();
    expect(queryClient.getQueryData(['private', 'subjects'])).toBeUndefined();
  });
});
