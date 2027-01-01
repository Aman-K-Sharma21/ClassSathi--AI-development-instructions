import { useQueryClient } from '@tanstack/react-query';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { isApiError } from '@/lib/errors';
import {
  apiClient,
  configureAuthHandlers,
  hasCsrfToken,
  setAccessToken,
  setCsrfToken,
} from '@/services/apiClient';
import * as authService from '@/services/authService';
import type {
  ApiSuccessResponse,
  AuthUser,
  LoginRequest,
  RegisterRequest,
  UserProfile,
} from '@/types/api';

export type AuthStatus =
  | 'loading'
  | 'authenticated'
  | 'unauthenticated'
  | 'unavailable';

export interface LogoutResult {
  warning: string | null;
}

export interface UpdateProfileRequest {
  display_name?: string;
  timezone?: string;
}

export type AuthContextUser = AuthUser &
  Partial<Pick<UserProfile, 'created_at'>>;

export interface AuthContextValue {
  status: AuthStatus;
  user: AuthContextUser | null;
  authError: string | null;
  isAuthenticated: boolean;
  isInitializing: boolean;
  login: (input: LoginRequest) => Promise<AuthUser>;
  register: (input: RegisterRequest) => Promise<AuthUser>;
  logout: () => Promise<LogoutResult>;
  retrySessionRestore: () => void;
  refreshSession: () => Promise<boolean>;
  reloadProfile: () => Promise<AuthUser>;
  updateProfile: (payload: UpdateProfileRequest) => Promise<AuthUser>;
}

const SESSION_UNAVAILABLE_MESSAGE =
  'ClassSathi could not verify your session right now. Please try again.';

const AuthContext = createContext<AuthContextValue | null>(null);

function getUnavailableMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.status === 0) {
      return 'Could not connect to the ClassSathi API. Check your connection and try again.';
    }

    if (error.status >= 500) {
      return 'The ClassSathi API is having trouble right now. Please try again in a moment.';
    }

    if (error.status === 403 && error.code === 'csrf_failed') {
      return 'Your session could not be verified. Please try again.';
    }
  }

  return SESSION_UNAVAILABLE_MESSAGE;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUser] = useState<AuthContextUser | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [restoreKey, setRestoreKey] = useState(0);

  const clearSession = useCallback(() => {
    setAccessToken(null);
    setCsrfToken(null);
    queryClient.clear();
    setUser(null);
    setAuthError(null);
    setStatus('unauthenticated');
  }, [queryClient]);

  useEffect(() => {
    configureAuthHandlers({
      refresh: async () => authService.refreshSession(),
      onUnauthorized: clearSession,
    });

    return () => {
      configureAuthHandlers({ refresh: null, onUnauthorized: null });
    };
  }, [clearSession]);

  useEffect(() => {
    let cancelled = false;

    async function restoreSession() {
      if (!hasCsrfToken()) {
        if (!cancelled) {
          setUser(null);
          setAuthError(null);
          setStatus('unauthenticated');
        }
        return;
      }

      let refresh: Awaited<ReturnType<typeof authService.refreshSession>>;

      try {
        refresh = await authService.refreshSession();
      } catch {
        if (!cancelled) {
          setUser(null);
          setAuthError(SESSION_UNAVAILABLE_MESSAGE);
          setStatus('unavailable');
        }
        return;
      }

      if (cancelled) {
        return;
      }

      if (refresh.status === 'unauthenticated') {
        setUser(null);
        setAuthError(null);
        setStatus('unauthenticated');
        return;
      }

      if (refresh.status === 'unavailable') {
        setUser(null);
        setAuthError(getUnavailableMessage(refresh.error));
        setStatus('unavailable');
        return;
      }

      try {
        const profile = await authService.getCurrentUser({
          skipAuthRetry: true,
        });

        if (cancelled) {
          return;
        }

        setUser(profile);
        setAuthError(null);
        setStatus('authenticated');
      } catch (error) {
        if (cancelled) {
          return;
        }

        if (authService.isSessionRejection(error)) {
          setAccessToken(null);
          setCsrfToken(null);
          setUser(null);
          setAuthError(null);
          setStatus('unauthenticated');
        } else {
          setUser(null);
          setAuthError(getUnavailableMessage(error));
          setStatus('unavailable');
        }
      }
    }

    void restoreSession();

    return () => {
      cancelled = true;
    };
  }, [restoreKey]);

  const retrySessionRestore = useCallback(() => {
    setAuthError(null);
    setUser(null);
    setStatus('loading');
    setRestoreKey((key) => key + 1);
  }, []);

  const applySession = useCallback(
    (session: {
      user: AuthUser;
      access_token: string;
      csrf_token: string;
    }): AuthUser => {
      queryClient.clear();
      setAccessToken(session.access_token);
      setCsrfToken(session.csrf_token);
      setUser(session.user);
      setAuthError(null);
      setStatus('authenticated');
      return session.user;
    },
    [queryClient],
  );

  const login = useCallback(
    async (input: LoginRequest) => {
      const session = await authService.login(input);
      return applySession(session);
    },
    [applySession],
  );

  const register = useCallback(
    async (input: RegisterRequest) => {
      const session = await authService.register(input);
      return applySession(session);
    },
    [applySession],
  );

  const logout = useCallback(async (): Promise<LogoutResult> => {
    let warning: string | null = null;

    try {
      await authService.logout();
    } catch {
      warning =
        'You signed out on this device, but the server session could not be ended. Reloading may sign you in again.';
    }

    clearSession();
    return { warning };
  }, [clearSession]);

  const refreshSession = useCallback(async (): Promise<boolean> => {
    const outcome = await authService.refreshSession();
    if (outcome.status === 'refreshed') {
      try {
        const profile = await authService.getCurrentUser({
          skipAuthRetry: true,
        });
        setUser(profile);
        setAuthError(null);
        setStatus('authenticated');
        return true;
      } catch {
        return false;
      }
    }
    setUser(null);
    setAuthError(
      outcome.status === 'unavailable'
        ? getUnavailableMessage(outcome.error)
        : null,
    );
    setStatus(
      outcome.status === 'unavailable' ? 'unavailable' : 'unauthenticated',
    );
    return false;
  }, []);

  const reloadProfile = useCallback(async (): Promise<AuthUser> => {
    const profile = await authService.getCurrentUser({ skipAuthRetry: true });
    setUser(profile);
    return profile;
  }, []);

  const updateProfile = useCallback(
    async (payload: UpdateProfileRequest): Promise<AuthUser> => {
      const response = await apiClient.patch<ApiSuccessResponse<AuthUser>>(
        '/users/me',
        payload,
      );
      setUser(response.data);
      return response.data;
    },
    [],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      authError,
      isAuthenticated: status === 'authenticated',
      isInitializing: status === 'loading',
      login,
      register,
      logout,
      retrySessionRestore,
      refreshSession,
      reloadProfile,
      updateProfile,
    }),
    [
      status,
      user,
      authError,
      login,
      register,
      logout,
      retrySessionRestore,
      refreshSession,
      reloadProfile,
      updateProfile,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);

  if (!context) {
    throw new Error('useAuth must be used within AuthProvider.');
  }

  return context;
}
