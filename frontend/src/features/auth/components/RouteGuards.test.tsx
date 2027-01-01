import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  configureAuthHandlers,
  setAccessToken,
  setCsrfToken,
  API_BASE_URL,
} from '@/services/apiClient';
import { AuthProvider } from '../AuthContext';
import { ProtectedRoute, PublicOnlyRoute } from './RouteGuards';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const profile = {
  id: '8b6c1cab-5f8e-4ab8-9d26-e659507c82c2',
  email: 'student@example.edu',
  display_name: 'Student',
  timezone: 'Asia/Kolkata',
  created_at: '2026-12-24T10:00:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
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

function clearCsrfCookie(): void {
  document.cookie = 'classsathi_csrf=; Max-Age=0; path=/';
}

function renderPrivateRoute() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={['/lectures']}>
          <Routes>
            <Route element={<ProtectedRoute />}>
              <Route path="/lectures" element={<div>Private workspace</div>} />
            </Route>
            <Route element={<PublicOnlyRoute />}>
              <Route path="/login" element={<div>Login page</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  configureAuthHandlers({ refresh: null, onUnauthorized: null });
  setAccessToken(null);
  setCsrfToken(null);
  clearCsrfCookie();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('ProtectedRoute session states', () => {
  it('redirects to login when there is no session', async () => {
    vi.stubGlobal('fetch', vi.fn());

    renderPrivateRoute();

    await waitFor(() => {
      expect(screen.getByText('Login page')).toBeTruthy();
    });

    expect(screen.queryByText('Private workspace')).toBeNull();
  });

  it('shows a retry screen during an outage and opens the workspace after retry', async () => {
    document.cookie = 'classsathi_csrf=csrf-cookie; path=/';
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);

    renderPrivateRoute();

    await waitFor(() => {
      expect(
        screen.getByText('We can’t check your session right now'),
      ).toBeTruthy();
    });

    expect(screen.queryByText('Login page')).toBeNull();
    expect(screen.queryByText('Private workspace')).toBeNull();
    expect(
      screen.getByText(/The authentication service is temporarily unavailable/),
    ).toBeTruthy();

    fetchMock.mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);

      if (url.endsWith('/auth/refresh')) {
        return Promise.resolve(refreshSuccess());
      }

      if (url.endsWith('/auth/me')) {
        return Promise.resolve(jsonResponse({ data: profile }));
      }

      return Promise.reject(new Error(`Unexpected request: ${url}`));
    });

    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));

    await waitFor(() => {
      expect(screen.getByText('Private workspace')).toBeTruthy();
    });

    const refreshUrls = fetchMock.mock.calls
      .map(([input]) => String(input))
      .filter((url) => url === `${API_BASE_URL}/auth/refresh`);
    expect(refreshUrls).toHaveLength(2);
  });
});
