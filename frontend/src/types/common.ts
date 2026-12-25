/**
 * Shared TypeScript types aligned with docs/api-contract.md.
 *
 * Contract conventions:
 * - IDs are UUID strings.
 * - Timestamps are ISO-8601 UTC strings ending in 'Z'.
 * - Date-only values use YYYY-MM-DD.
 * - Property names use snake_case.
 */

export type UUID = string;
export type ISODateTime = string;
export type ISODate = string;

export interface ApiSuccessResponse<T> {
  data: T;
}

export interface PaginationMeta {
  limit: number;
  offset: number;
  total: number;
}

export interface PaginatedData<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface ApiErrorDetail {
  field?: string;
  message: string;
  type?: string;
}

export interface ApiErrorPayload {
  code: string;
  message: string;
  details: ApiErrorDetail[];
  request_id: string;
}

export interface ApiErrorResponse {
  error: ApiErrorPayload;
}

/** Authenticated user returned by /auth/register, /auth/login, and /users/me. */
export interface UserProfile {
  id: UUID;
  email: string;
  display_name: string;
  timezone: string;
  created_at?: ISODateTime;
}

/** Token response returned by /auth/register and /auth/login. */
export interface AuthSessionData {
  user: UserProfile;
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
}

/** Token refresh response returned by /auth/refresh. */
export interface RefreshTokenData {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface PaginationParams {
  limit?: number;
  offset?: number;
}

export type AsyncStatus = 'idle' | 'loading' | 'success' | 'error';
