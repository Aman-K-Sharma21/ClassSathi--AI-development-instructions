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
export const CSRF_HEADER_NAME = 'X-CSRF-Token';
export const API_BASE_URL = env.apiBaseUrl;

let inMemoryAccessToken: string | null = null;
let refreshTokenHandler: (() => Promise<unknown>) | null = null;
let unauthorizedHandler: (() => void) | null = null;
let activeRefreshPromise: Promise<unknown> | null = null;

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
  handler: (() => Promise<unknown>) | null,
): void {
  refreshTokenHandler = handler;
}

let csrfTokenValue: string | null = null;

export function configureAuthHandlers(handlers: {
  refresh: (() => Promise<unknown>) | null;
  onUnauthorized?: (() => void) | null;
}): void {
  setRefreshTokenHandler(handlers.refresh);
  unauthorizedHandler = handlers.onUnauthorized ?? null;
}

export function setCsrfToken(token: string | null): void {
  csrfTokenValue = token;
  if (typeof document !== 'undefined') {
    if (token) {
      document.cookie = CSRF_COOKIE_NAME + '=' + encodeURIComponent(token) + '; path=/';
    } else {
      document.cookie = CSRF_COOKIE_NAME + '=; max-age=0; path=/';
    }
  }
}

export function hasCsrfToken(): boolean {
  return !!(csrfTokenValue || readCookie(CSRF_COOKIE_NAME));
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
  skipAuthRetry?: boolean;
}

export type QueryValue = string | number | boolean | undefined | null;

export interface UploadProgressEvent {
  loaded: number;
  total: number;
  percent: number | null;
}

export type UploadProgressHandler = (event: UploadProgressEvent) => void;

export interface UploadOptions extends RequestOptions {
  onProgress?: UploadProgressHandler;
  signal?: AbortSignal;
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

type RefreshOutcome = 'refreshed' | 'unauthenticated' | 'unavailable';

function authUnavailableError(requestId: string | null = null): ApiError {
  return new ApiError(503, {
    code: 'auth_unavailable',
    message: 'Session verification is temporarily unavailable. Please try again.',
    details: [],
    request_id: requestId,
  });
}

async function trySingleRefresh(): Promise<RefreshOutcome> {
  if (!refreshTokenHandler) {
    return 'unauthenticated';
  }
  if (!activeRefreshPromise) {
    activeRefreshPromise = Promise.resolve(refreshTokenHandler()).finally(() => {
      activeRefreshPromise = null;
    });
  }

  let result: unknown;
  try {
    result = await activeRefreshPromise;
  } catch {
    return 'unavailable';
  }

  if (typeof result === 'object' && result !== null && 'status' in result) {
    const outcome = result as {
      status?: string;
      accessToken?: string;
      csrfToken?: string;
    };
    if (outcome.status === 'refreshed') {
      if (typeof outcome.accessToken === 'string' && outcome.accessToken) {
        setAccessToken(outcome.accessToken);
      }
      return 'refreshed';
    }
    if (outcome.status === 'unauthenticated') {
      clearAccessToken();
      unauthorizedHandler?.();
      return 'unauthenticated';
    }
    return 'unavailable';
  }

  if (result) {
    return 'refreshed';
  }
  clearAccessToken();
  unauthorizedHandler?.();
  return 'unauthenticated';
}

function parseXhrError(xhr: XMLHttpRequest): ApiError {
  let body: unknown = null;
  try {
    body = xhr.responseText ? JSON.parse(xhr.responseText) : null;
  } catch {
    body = null;
  }
  const retryAfter = parseRetryAfter(xhr.getResponseHeader('Retry-After'));
  if (isApiErrorResponse(body)) {
    return new ApiError(xhr.status, {
      ...body.error,
      retry_after: retryAfter,
    });
  }
  return new ApiError(xhr.status, {
    code: xhr.status >= 500 ? 'internal_error' : 'request_failed',
    message: xhr.statusText || `Request failed with status ${xhr.status}.`,
    details: [],
    request_id: xhr.getResponseHeader('X-Request-ID'),
    retry_after: retryAfter,
  });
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
    if (err instanceof Error && err.name === 'AbortError') {
      throw err;
    }
    throw new ApiError(0, {
      code: 'network_error',
      message:
        'Could not connect to the ClassSathi API. Check your connection and try again.',
      details: [],
      request_id: null,
    });
  }

  if (response.status === 401 && auth && !hasRetried && !options.skipAuthRetry && refreshTokenHandler) {
    const outcome = await trySingleRefresh();
    if (outcome === 'refreshed') {
      return request<T>(method, path, body, options, true);
    }
    if (outcome === 'unavailable') {
      throw authUnavailableError(response.headers.get('X-Request-ID'));
    }
  }

  if (!response.ok) {
    const error = await parseErrorResponse(response);
    if (
      response.status === 401 &&
      auth &&
      hasRetried &&
      !options.skipAuthRetry
    ) {
      clearAccessToken();
      unauthorizedHandler?.();
    }
    throw error;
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

function uploadWithProgress<T>(
  path: string,
  body: unknown,
  options: UploadOptions,
  hasRetried: boolean,
): Promise<T> {
  const {
    onProgress,
    signal,
    query,
    auth = true,
    csrf = false,
    headers: customHeaders,
    credentials = 'omit',
    skipAuthRetry = false,
  } = options;

  if (signal?.aborted) {
    return Promise.reject(
      new DOMException('The operation was aborted.', 'AbortError'),
    );
  }

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const headers = new Headers(customHeaders);

    if (auth && inMemoryAccessToken && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${inMemoryAccessToken}`);
    }
    if (!headers.has('Accept')) {
      headers.set('Accept', 'application/json');
    }
    if (csrf && !headers.has(CSRF_HEADER_NAME)) {
      const csrfToken = readCookie(CSRF_COOKIE_NAME);
      if (csrfToken) {
        headers.set(CSRF_HEADER_NAME, csrfToken);
      }
    }

    let settled = false;
    const cleanup = () => {
      signal?.removeEventListener('abort', handleAbort);
    };
    const resolveOnce = (value: T) => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve(value);
    };
    const rejectOnce = (reason: unknown) => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(reason);
    };
    const handleAbort = () => {
      xhr.abort();
    };

    xhr.open('POST', buildUrl(path, query), true);
    if (credentials === 'include') {
      xhr.withCredentials = true;
    }
    headers.forEach((value, key) => {
      xhr.setRequestHeader(key, value);
    });

    xhr.upload.addEventListener('progress', (event: Event) => {
      const progress = event as ProgressEvent;
      const loaded = typeof progress.loaded === 'number' ? progress.loaded : 0;
      const total =
        progress.lengthComputable && typeof progress.total === 'number'
          ? progress.total
          : 0;
      const percent =
        progress.lengthComputable && total > 0
          ? Math.round((loaded / total) * 100)
          : null;
      onProgress?.({ loaded, total, percent });
    });

    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        if (xhr.status === 204 || !xhr.responseText) {
          resolveOnce(undefined as T);
          return;
        }
        try {
          resolveOnce(JSON.parse(xhr.responseText) as T);
        } catch {
          rejectOnce(
            new ApiError(xhr.status, {
              code: 'invalid_response',
              message: 'The server returned an invalid response.',
              details: [],
              request_id: xhr.getResponseHeader('X-Request-ID'),
            }),
          );
        }
        return;
      }

      const error = parseXhrError(xhr);
      if (
        xhr.status === 401 &&
        auth &&
        !hasRetried &&
        !skipAuthRetry &&
        refreshTokenHandler
      ) {
        void trySingleRefresh().then((outcome) => {
          if (outcome === 'refreshed') {
            uploadWithProgress<T>(path, body, options, true).then(
              resolveOnce,
              rejectOnce,
            );
            return;
          }
          if (outcome === 'unavailable') {
            rejectOnce(authUnavailableError(xhr.getResponseHeader('X-Request-ID')));
            return;
          }
          rejectOnce(error);
        });
        return;
      }

      if (
        xhr.status === 401 &&
        auth &&
        hasRetried &&
        !skipAuthRetry
      ) {
        clearAccessToken();
        unauthorizedHandler?.();
      }
      rejectOnce(error);
    });

    xhr.addEventListener('error', () => {
      rejectOnce(
        new ApiError(0, {
          code: 'network_error',
          message:
            'Could not connect to the ClassSathi API. Check your connection and try again.',
          details: [],
          request_id: null,
        }),
      );
    });

    xhr.addEventListener('abort', () => {
      rejectOnce(new DOMException('The operation was aborted.', 'AbortError'));
    });

    xhr.addEventListener('timeout', () => {
      rejectOnce(
        new ApiError(0, {
          code: 'network_error',
          message:
            'Could not connect to the ClassSathi API. Check your connection and try again.',
          details: [],
          request_id: null,
        }),
      );
    });

    signal?.addEventListener('abort', handleAbort, { once: true });
    xhr.send((body ?? null) as XMLHttpRequestBodyInit | null);
  });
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

  upload<T>(path: string, body?: unknown, options: UploadOptions = {}): Promise<T> {
    return uploadWithProgress<T>(path, body, options, false);
  },
};
