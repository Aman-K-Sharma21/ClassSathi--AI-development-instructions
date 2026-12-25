import { env } from '../config/env';
import type { ApiErrorPayload, ApiErrorResponse } from '../types/common';

/**
 * Single shared HTTP client for all ClassSathi frontend API calls.
 *
 * Teammates 2 and 3 must import `apiClient` (and optionally `ApiError`) from
 * `src/services/apiClient.ts` rather than calling `fetch` directly or creating
 * duplicate HTTP clients.
 *
 * Security rules (per docs/api-contract.md):
 * - Access JWT is held ONLY in memory here; NEVER persisted in localStorage.
 * - Auth endpoints that use cookies send `credentials: 'include'`.
 * - Refresh/logout send `X-CSRF-Token` read from the `classsathi_csrf` cookie.
 */

export const CSRF_COOKIE_NAME = 'classsathi_csrf';

let inMemoryAccessToken: string | null = null;
let refreshTokenHandler: (() => Promise<boolean>) | null = null;
let activeRefreshPromise: Promise<boolean> | null = null;

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function clearAccessToken(): void {
  inMemoryAccessToken = null;
}

/**
 * Registers a modular refresh callback (owned by AuthContext) so a single 401
 * on an authenticated request can attempt one token refresh before failing.
 */
export function setRefreshTokenHandler(
  handler: (() => Promise<boolean>) | null,
): void {
  refreshTokenHandler = handler;
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null;
  }
  const prefix = `${encodeURIComponent(name)}=`;
  const parts = document.cookie.split(';');
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details: ApiErrorPayload['details'];
  public readonly requestId: string | null;
  public readonly retryAfter: number | null;

  constructor(
    status: number,
    payload: {
      code: string;
      message: string;
      details?: ApiErrorPayload['details'];
      request_id?: string | null;
      retry_after?: number | null;
    },
  ) {
    super(payload.message);
    this.name = 'ApiError';
    this.status = status;
    this.code = payload.code;
    this.details = payload.details ?? [];
    this.requestId = payload.request_id ?? null;
    this.retryAfter = payload.retry_after ?? null;
  }

  public getFieldErrors(): Record<string, string> {
    const map: Record<string, string> = {};
    for (const detail of this.details) {
      if (detail.field && !(detail.field in map)) {
        map[detail.field] = detail.message;
      }
    }
    return map;
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body' | 'method'> {
  query?: Record<string, string | number | boolean | undefined | null>;
  /** Set false for public endpoints or refresh/logout where Bearer isn't sent. */
  auth?: boolean;
  /** Set true to attach X-CSRF-Token header from the classsathi_csrf cookie. */
  csrf?: boolean;
  /** Automatically send cookies (defaults to 'omit' unless set). */
  credentials?: RequestCredentials;
}

type HttpMethod = 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';

function buildUrl(
  path: string,
  query?: Record<string, string | number | boolean | undefined | null>,
): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const fullPath = `${env.apiBaseUrl}${normalizedPath}`;
  const isAbsolute =
    fullPath.startsWith('http://') || fullPath.startsWith('https://');
  const origin =
    typeof window !== 'undefined' && window.location?.origin
      ? window.location.origin
      : 'http://127.0.0.1:8000';
  const url = isAbsolute ? new URL(fullPath) : new URL(fullPath, origin);

  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value));
      }
    }
  }

  return url.toString();
}

function parseRetryAfter(headerValue: string | null): number | null {
  if (!headerValue) {
    return null;
  }
  const seconds = Number(headerValue.trim());
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : null;
}

function isApiErrorResponse(value: unknown): value is ApiErrorResponse {
  if (typeof value !== 'object' || value === null || !('error' in value)) {
    return false;
  }
  const err = (value as Record<string, unknown>).error;
  return (
    typeof err === 'object' &&
    err !== null &&
    typeof (err as Record<string, unknown>).code === 'string' &&
    typeof (err as Record<string, unknown>).message === 'string'
  );
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Response was not JSON.
  }

  const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));

  if (isApiErrorResponse(body)) {
    return new ApiError(response.status, {
      ...body.error,
      retry_after: retryAfter,
    });
  }

  return new ApiError(response.status, {
    code: response.status >= 500 ? 'internal_error' : 'request_failed',
    message: response.statusText || `Request failed with status ${response.status}.`,
    details: [],
    request_id: response.headers.get('X-Request-ID'),
    retry_after: retryAfter,
  });
}

async function trySingleRefresh(): Promise<boolean> {
  if (!refreshTokenHandler) {
    return false;
  }
  if (!activeRefreshPromise) {
    activeRefreshPromise = refreshTokenHandler().finally(() => {
      activeRefreshPromise = null;
    });
  }
  return activeRefreshPromise;
}

async function request<T>(
  method: HttpMethod,
  path: string,
  body?: unknown,
  options: RequestOptions = {},
  hasRetried = false,
): Promise<T> {
  const {
    query,
    auth = true,
    csrf = false,
    headers: customHeaders,
    credentials = 'omit',
    ...rest
  } = options;

  const headers = new Headers(customHeaders);

  if (auth && inMemoryAccessToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${inMemoryAccessToken}`);
  }

  if (csrf && !headers.has('X-CSRF-Token')) {
    const csrfToken = readCookie(CSRF_COOKIE_NAME);
    if (csrfToken) {
      headers.set('X-CSRF-Token', csrfToken);
    }
  }

  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  let serializedBody: BodyInit | undefined;

  if (body !== undefined) {
    if (isFormData) {
      serializedBody = body;
      // Do not set Content-Type manually for FormData; browser adds boundary.
    } else {
      if (!headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
      }
      serializedBody = JSON.stringify(body);
    }
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: serializedBody,
      credentials,
      ...rest,
    });
  } catch (err) {
    throw new ApiError(0, {
      code: 'network_error',
      message:
        err instanceof Error
          ? err.message
          : 'Unable to reach the ClassSathi API. Check your connection and try again.',
      details: [],
      request_id: null,
    });
  }

  if (response.status === 401 && auth && !hasRetried && refreshTokenHandler) {
    const refreshed = await trySingleRefresh();
    if (refreshed) {
      return request<T>(method, path, body, options, true);
    }
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  if (!text) {
    return undefined as T;
  }

  return JSON.parse(text) as T;
}

export const apiClient = {
  get<T>(path: string, options?: RequestOptions): Promise<T> {
    return request<T>('GET', path, undefined, options);
  },

  post<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>('POST', path, body, options);
  },

  patch<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>('PATCH', path, body, options);
  },

  put<T>(path: string, body?: unknown, options?: RequestOptions): Promise<T> {
    return request<T>('PUT', path, body, options);
  },

  delete<T>(path: string, options?: RequestOptions): Promise<T> {
    return request<T>('DELETE', path, undefined, options);
  },
};
