import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  API_BASE_URL,
  configureAuthHandlers,
  getAccessToken,
  setAccessToken,
  setCsrfToken,
  apiClient,
} from './apiClient';
import {
  getCurrentUser,
  login,
  logout,
  refreshSession,
  register,
  type RefreshResult,
} from './authService';
import type { AuthSessionData, UserProfile } from '@/types/api';

const sessionData: AuthSessionData = {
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
  ...sessionData.user,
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

function clearCsrfCookie(): void {
  document.cookie = 'classsathi_csrf=; Max-Age=0; path=/';
}

afterEach(() => {
  configureAuthHandlers({ refresh: null, onUnauthorized: null });
  setAccessToken(null);
  setCsrfToken(null);
  clearCsrfCookie();
  vi.unstubAllGlobals();
});

describe('login and registration requests', () => {
  it('sends the login payload with credentials and without a bearer token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: sessionData }),
    );
    vi.stubGlobal('fetch', fetchMock);
    setAccessToken('previous-token');

    const result = await login({
      email: 'student@example.edu',
      password: 'a long password phrase',
    });

    expect(result).toEqual(sessionData);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/auth/login`);
    expect(init.method).toBe('POST');
    expect(init.credentials).toBe('include');
    expect(headers.get('Authorization')).toBeNull();
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(init.body))).toEqual({
      email: 'student@example.edu',
      password: 'a long password phrase',
    });
  });

  it('sends the registration payload with credentials', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({ data: sessionData }, 201),
    );
    vi.stubGlobal('fetch', fetchMock);

    const result = await register({
      email: 'student@example.edu',
      password: 'a long password phrase',
      display_name: 'Student',
      timezone: 'Asia/Kolkata',
    });

    expect(result).toEqual(sessionData);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/auth/register`);
    expect(init.method).toBe('POST');
    expect(init.credentials).toBe('include');
    expect(headers.get('Authorization')).toBeNull();
    expect(JSON.parse(String(init.body))).toEqual({
      email: 'student@example.edu',
      password: 'a long password phrase',
      display_name: 'Student',
      timezone: 'Asia/Kolkata',
    });
  });

  it('surfaces backend login errors as ApiError values', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(401, 'invalid_credentials', 'Invalid email or password.'),
        ),
    );

    await expect(
      login({ email: 'student@example.edu', password: 'wrong password' }),
    ).rejects.toMatchObject({
      status: 401,
      code: 'invalid_credentials',
      message: 'Invalid email or password.',
    });
  });
});

describe('refreshSession', () => {
  it('shares one refresh request for concurrent callers in one tab', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';

    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          access_token: 'refreshed-access',
          token_type: 'bearer',
          expires_in: 900,
          csrf_token: 'refreshed-csrf',
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const [first, second] = await Promise.all([
      refreshSession(),
      refreshSession(),
    ]);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(first).toEqual({
      status: 'refreshed',
      accessToken: 'refreshed-access',
      csrfToken: 'refreshed-csrf',
    });
    expect(second).toEqual(first);
    expect(getAccessToken()).toBe('refreshed-access');

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/auth/refresh`);
    expect(init.credentials).toBe('include');
    expect(headers.get('X-CSRF-Token')).toBe('csrf-cookie');
  });

  it('takes the cross-tab Web Lock before sending the refresh request', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';

    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        data: {
          access_token: 'refreshed-access',
          token_type: 'bearer',
          expires_in: 900,
          csrf_token: 'refreshed-csrf',
        },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    const lockRequest = vi.fn(
      async (_name: string, callback: () => Promise<unknown>) => callback(),
    );
    Object.defineProperty(navigator, 'locks', {
      value: { request: lockRequest },
      configurable: true,
    });

    try {
      const result = await refreshSession();

      expect(result.status).toBe('refreshed');
      expect(lockRequest).toHaveBeenCalledWith(
        'classsathi-auth-refresh',
        expect.any(Function),
      );

      const calledAfterLock = lockRequest.mock.invocationCallOrder[0];
      const fetchedAfterLock = fetchMock.mock.invocationCallOrder[0];
      expect(calledAfterLock).toBeLessThan(fetchedAfterLock);
    } finally {
      Reflect.deleteProperty(navigator, 'locks');
    }
  });

  it('treats 401 invalid_refresh_session as an unauthenticated session', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    setAccessToken('stale-access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            401,
            'invalid_refresh_session',
            'A valid refresh session is required.',
          ),
        ),
    );

    const result: RefreshResult = await refreshSession();

    expect(result.status).toBe('unauthenticated');
    expect(getAccessToken()).toBeNull();
  });

  it('treats 403 csrf_failed as temporarily unavailable, not signed out', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    setAccessToken('existing-access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(errorResponse(403, 'csrf_failed', 'CSRF validation failed.')),
    );

    const result = await refreshSession();

    expect(result.status).toBe('unavailable');
    expect(getAccessToken()).toBe('existing-access');
  });

  it('treats a server error as temporarily unavailable', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(500, 'internal_error', 'The request failed.'),
        ),
    );

    const result = await refreshSession();

    expect(result.status).toBe('unavailable');
  });

  it('treats a network failure as temporarily unavailable', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new TypeError('Failed to fetch')),
    );

    const result = await refreshSession();

    expect(result.status).toBe('unavailable');
  });
});

describe('private requests with an expired access token', () => {
  it('refreshes once and retries the request', async () => {
    const refreshHandler = vi.fn().mockResolvedValue({
      status: 'refreshed',
      accessToken: 'fresh-access',
    });
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('expired-access');

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        errorResponse(401, 'invalid_token', 'The access token is invalid or expired.'),
      )
      .mockResolvedValueOnce(jsonResponse({ data: { items: [] } }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await apiClient.get<{ data: { items: string[] } }>(
      '/subjects',
    );

    expect(result.data.items).toEqual([]);
    expect(refreshHandler).toHaveBeenCalledTimes(1);
    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(2);

    const retryHeaders = new Headers(
      (fetchMock.mock.calls[1] as [string, RequestInit])[1].headers,
    );
    expect(retryHeaders.get('Authorization')).toBe('Bearer fresh-access');
  });

  it('shares one refresh for concurrent private requests in one tab', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshSession, onUnauthorized });
    setAccessToken('expired-access');

    let refreshResolve!: (response: Response) => void;
    const refreshResponse = new Promise<Response>((resolve) => {
      refreshResolve = resolve;
    });
    let subjectCalls = 0;

    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return refreshResponse;
      }

      if (url.endsWith('/subjects')) {
        subjectCalls += 1;
        return Promise.resolve(
          subjectCalls <= 2
            ? errorResponse(
                401,
                'invalid_token',
                'The access token is invalid or expired.',
              )
            : jsonResponse({ data: { items: [] } }),
        );
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const first = apiClient.get('/subjects');
    const second = apiClient.get('/subjects');

    await vi.waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    refreshResolve(
      jsonResponse({
        data: {
          access_token: 'fresh-access',
          token_type: 'bearer',
          expires_in: 900,
          csrf_token: 'fresh-csrf',
        },
      }),
    );

    await Promise.all([first, second]);

    const refreshCalls = fetchMock.mock.calls.filter(([input]) =>
      String(input).endsWith('/auth/refresh'),
    );
    expect(refreshCalls).toHaveLength(1);
    expect(subjectCalls).toBe(4);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('signs out when refresh confirms the session is invalid', async () => {
    const refreshHandler = vi
      .fn()
      .mockResolvedValue({ status: 'unauthenticated' });
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('expired-access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            401,
            'authentication_required',
            'A valid access token is required.',
          ),
        ),
    );

    await expect(apiClient.get('/subjects')).rejects.toMatchObject({
      status: 401,
      code: 'authentication_required',
    });

    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBeNull();
  });

  it('keeps the session and throws auth_unavailable during a refresh outage', async () => {
    const refreshHandler = vi
      .fn()
      .mockResolvedValue({ status: 'unavailable' });
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('expired-access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            401,
            'invalid_token',
            'The access token is invalid or expired.',
          ),
        ),
    );

    await expect(apiClient.get('/subjects')).rejects.toMatchObject({
      status: 503,
      code: 'auth_unavailable',
    });

    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(getAccessToken()).toBe('expired-access');
  });

  it('treats a thrown refresh handler as a temporary outage', async () => {
    const refreshHandler = vi
      .fn()
      .mockRejectedValue(new Error('Unexpected failure'));
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('expired-access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(
            401,
            'invalid_token',
            'The access token is invalid or expired.',
          ),
        ),
    );

    await expect(apiClient.get('/subjects')).rejects.toMatchObject({
      code: 'auth_unavailable',
    });

    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(getAccessToken()).toBe('expired-access');
  });

  it('stops after one retry when the fresh access token is still rejected', async () => {
    const refreshHandler = vi.fn().mockResolvedValue({
      status: 'refreshed',
      accessToken: 'fresh-access',
    });
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('expired-access');

    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        errorResponse(401, 'invalid_token', 'The access token is invalid or expired.'),
      );
    vi.stubGlobal('fetch', fetchMock);

    await expect(apiClient.get('/subjects')).rejects.toMatchObject({
      status: 401,
      code: 'invalid_token',
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(refreshHandler).toHaveBeenCalledTimes(1);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    expect(getAccessToken()).toBeNull();
  });

  it('does not refresh a request marked skipAuthRetry', async () => {
    const refreshHandler = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized: vi.fn() });
    setAccessToken('access');
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          errorResponse(401, 'invalid_token', 'The access token is invalid or expired.'),
        ),
    );

    await expect(
      apiClient.get('/auth/me', { skipAuthRetry: true }),
    ).rejects.toMatchObject({ status: 401 });

    expect(refreshHandler).not.toHaveBeenCalled();
  });

  it('reports a network failure without clearing the session', async () => {
    const refreshHandler = vi.fn();
    const onUnauthorized = vi.fn();
    configureAuthHandlers({ refresh: refreshHandler, onUnauthorized });
    setAccessToken('access');
    vi.stubGlobal(
      'fetch',
      vi.fn().mockRejectedValue(new TypeError('Failed to fetch')),
    );

    await expect(apiClient.get('/subjects')).rejects.toMatchObject({
      status: 0,
      code: 'network_error',
    });

    expect(refreshHandler).not.toHaveBeenCalled();
    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(getAccessToken()).toBe('access');
  });
});

describe('logout and current user requests', () => {
  it('sends logout with credentials and the CSRF header', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal('fetch', fetchMock);

    await logout();

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/auth/logout`);
    expect(init.method).toBe('POST');
    expect(init.credentials).toBe('include');
    expect(headers.get('X-CSRF-Token')).toBe('csrf-cookie');
    expect(headers.get('Authorization')).toBeNull();
  });

  it('loads the current user with the in-memory bearer token', async () => {
    setAccessToken('access-token');
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ data: profile }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await getCurrentUser();

    expect(result).toEqual(profile);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    const headers = new Headers(init.headers);

    expect(url).toBe(`${API_BASE_URL}/auth/me`);
    expect(headers.get('Authorization')).toBe('Bearer access-token');
  });
});
