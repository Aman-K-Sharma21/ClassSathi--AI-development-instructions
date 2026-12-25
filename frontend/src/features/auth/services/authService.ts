import { env } from '../../../config/env';
import { apiClient, clearAccessToken, setAccessToken } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  AuthSessionData,
  RefreshTokenData,
  UserProfile,
} from '../../../types/common';

/**
 * Authentication and current-user service matching docs/api-contract.md.
 *
 * Security rules:
 * - Access tokens are stored ONLY in memory via `apiClient.setAccessToken`.
 * - Refresh and logout rely on the HttpOnly `classsathi_refresh` cookie plus
 *   the `X-CSRF-Token` header matching the `classsathi_csrf` cookie.
 * - Never store access or refresh tokens in localStorage or sessionStorage.
 *
 * Mock mode:
 * - When `env.useMockData` is true, clearly labelled demo user data is returned
 *   so the frontend shell can be explored before backend auth endpoints are live.
 */

export interface RegisterRequest {
  email: string;
  password: string;
  display_name: string;
  timezone?: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface UpdateProfileRequest {
  display_name?: string;
  timezone?: string;
}

const DEMO_USER_BASE: UserProfile = {
  id: '8b6c1cab-5f8e-4ab8-9d26-e659507c82c2',
  email: 'sam@example.edu',
  display_name: 'Sam (Demo Student)',
  timezone: 'Asia/Kolkata',
  created_at: '2026-12-24T10:00:00Z',
};

let demoProfileState: UserProfile = { ...DEMO_USER_BASE };

function makeDemoSession(overrides?: Partial<UserProfile>): AuthSessionData {
  demoProfileState = {
    ...DEMO_USER_BASE,
    ...overrides,
  };
  return {
    user: { ...demoProfileState },
    access_token: 'mock-in-memory-token-demo-only',
    token_type: 'bearer',
    expires_in: 900,
  };
}

export const authService = {
  async register(payload: RegisterRequest): Promise<AuthSessionData> {
    if (env.useMockData) {
      const session = makeDemoSession({
        email: payload.email.trim(),
        display_name: payload.display_name.trim(),
        timezone: payload.timezone?.trim() || 'UTC',
      });
      setAccessToken(session.access_token);
      return session;
    }

    const res = await apiClient.post<ApiSuccessResponse<AuthSessionData>>(
      '/auth/register',
      payload,
      { auth: false, credentials: 'include' },
    );
    setAccessToken(res.data.access_token);
    return res.data;
  },

  async login(payload: LoginRequest): Promise<AuthSessionData> {
    if (env.useMockData) {
      const session = makeDemoSession({
        email: payload.email.trim(),
      });
      setAccessToken(session.access_token);
      return session;
    }

    const res = await apiClient.post<ApiSuccessResponse<AuthSessionData>>(
      '/auth/login',
      payload,
      { auth: false, credentials: 'include' },
    );
    setAccessToken(res.data.access_token);
    return res.data;
  },

  async refresh(): Promise<RefreshTokenData> {
    if (env.useMockData) {
      const data: RefreshTokenData = {
        access_token: 'mock-in-memory-token-demo-only',
        token_type: 'bearer',
        expires_in: 900,
      };
      setAccessToken(data.access_token);
      return data;
    }

    const res = await apiClient.post<ApiSuccessResponse<RefreshTokenData>>(
      '/auth/refresh',
      undefined,
      { auth: false, csrf: true, credentials: 'include' },
    );
    setAccessToken(res.data.access_token);
    return res.data;
  },

  async logout(): Promise<void> {
    try {
      if (!env.useMockData) {
        await apiClient.post<void>('/auth/logout', undefined, {
          auth: false,
          csrf: true,
          credentials: 'include',
        });
      }
    } finally {
      clearAccessToken();
    }
  },

  async getMe(): Promise<UserProfile> {
    if (env.useMockData) {
      return { ...demoProfileState };
    }

    const res = await apiClient.get<ApiSuccessResponse<UserProfile>>('/users/me');
    return res.data;
  },

  async updateMe(payload: UpdateProfileRequest): Promise<UserProfile> {
    if (env.useMockData) {
      demoProfileState = {
        ...demoProfileState,
        display_name: payload.display_name ?? demoProfileState.display_name,
        timezone: payload.timezone ?? demoProfileState.timezone,
      };
      return { ...demoProfileState };
    }

    const res = await apiClient.patch<ApiSuccessResponse<UserProfile>>(
      '/users/me',
      payload,
    );
    return res.data;
  },
};
