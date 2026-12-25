import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { env } from '../config/env';
import {
  authService,
  type LoginRequest,
  type RegisterRequest,
  type UpdateProfileRequest,
} from '../features/auth/services/authService';
import {
  CSRF_COOKIE_NAME,
  clearAccessToken,
  readCookie,
  setRefreshTokenHandler,
} from '../services/apiClient';
import type { UserProfile } from '../types/common';

/**
 * Shared authentication context.
 *
 * Keeps session state strictly in memory (never localStorage).
 * - In mock mode, users start signed out so LoginPage/RegisterPage can be
 *   tested directly without touching a backend.
 * - In live mode, if a readable CSRF cookie is present on mount, a single
 *   silent refresh is attempted via the HttpOnly refresh cookie.
 */

export interface AuthContextValue {
  user: UserProfile | null;
  isAuthenticated: boolean;
  isInitializing: boolean;
  login: (payload: LoginRequest) => Promise<UserProfile>;
  register: (payload: RegisterRequest) => Promise<UserProfile>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<boolean>;
  reloadProfile: () => Promise<UserProfile>;
  updateProfile: (payload: UpdateProfileRequest) => Promise<UserProfile>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export interface AuthProviderProps {
  children: ReactNode;
}

export function AuthProvider({ children }: AuthProviderProps) {
  const shouldAttemptInitialRefresh =
    !env.useMockData && readCookie(CSRF_COOKIE_NAME) !== null;

  const [user, setUser] = useState<UserProfile | null>(null);
  const [isInitializing, setIsInitializing] = useState<boolean>(
    shouldAttemptInitialRefresh,
  );

  const login = useCallback(async (payload: LoginRequest): Promise<UserProfile> => {
    const session = await authService.login(payload);
    setUser(session.user);
    return session.user;
  }, []);

  const register = useCallback(async (payload: RegisterRequest): Promise<UserProfile> => {
    const session = await authService.register(payload);
    setUser(session.user);
    return session.user;
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authService.logout();
    } finally {
      clearAccessToken();
      setUser(null);
    }
  }, []);

  const refreshAccessTokenOnly = useCallback(async (): Promise<boolean> => {
    try {
      await authService.refresh();
      return true;
    } catch {
      clearAccessToken();
      setUser(null);
      return false;
    }
  }, []);

  const refreshSession = useCallback(async (): Promise<boolean> => {
    try {
      await authService.refresh();
      const profile = await authService.getMe();
      setUser(profile);
      return true;
    } catch {
      clearAccessToken();
      setUser(null);
      return false;
    }
  }, []);

  const reloadProfile = useCallback(async (): Promise<UserProfile> => {
    const profile = await authService.getMe();
    setUser(profile);
    return profile;
  }, []);

  const updateProfile = useCallback(
    async (payload: UpdateProfileRequest): Promise<UserProfile> => {
      const updated = await authService.updateMe(payload);
      setUser(updated);
      return updated;
    },
    [],
  );

  useEffect(() => {
    setRefreshTokenHandler(refreshAccessTokenOnly);
    return () => setRefreshTokenHandler(null);
  }, [refreshAccessTokenOnly]);

  useEffect(() => {
    if (!shouldAttemptInitialRefresh) {
      return;
    }
    let active = true;
    refreshSession().finally(() => {
      if (active) {
        setIsInitializing(false);
      }
    });
    return () => {
      active = false;
    };
  }, [shouldAttemptInitialRefresh, refreshSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isAuthenticated: user !== null,
      isInitializing,
      login,
      register,
      logout,
      refreshSession,
      reloadProfile,
      updateProfile,
    }),
    [
      user,
      isInitializing,
      login,
      register,
      logout,
      refreshSession,
      reloadProfile,
      updateProfile,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider.');
  }
  return ctx;
}
