import type { ValidationErrorDetail } from '@/types/api';

export interface ApiErrorInit {
  status: number;
  code: string;
  message: string;
  details?: unknown;
  requestId?: string | null;
  retryAfter?: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;
  readonly retryAfter: string | null;

  constructor({
    status,
    code,
    message,
    details = null,
    requestId = null,
    retryAfter = null,
  }: ApiErrorInit) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }

  getFieldErrors(): Record<string, string> {
    if (!Array.isArray(this.details)) {
      return {};
    }

    const result: Record<string, string> = {};

    for (const item of this.details) {
      if (!isRecord(item)) {
        continue;
      }

      const field = typeof item.field === 'string' ? item.field : '';
      const message = typeof item.message === 'string' ? item.message : '';

      if (field && message && !(field in result)) {
        result[field] = message;
      }
    }

    return result;
  }
}

export function isApiError(error: unknown): error is ApiError {
  if (error instanceof ApiError) {
    return true;
  }
  if (!(error instanceof Error)) {
    return false;
  }
  const candidate = error as unknown as Record<string, unknown>;
  return (
    typeof candidate.status === 'number' &&
    typeof candidate.code === 'string' &&
    typeof candidate.message === 'string'
  );
}

export function getFieldErrors(error: unknown): Record<string, string> {
  return isApiError(error) ? error.getFieldErrors() : {};
}

export function getErrorMessage(
  error: unknown,
  fallback = 'Something went wrong. Please try again.',
): string {
  if (isApiError(error)) {
    return error.message || fallback;
  }

  if (error instanceof Error && error.message) {
    return error.message;
  }

  return fallback;
}

export function toValidationDetails(value: unknown): ValidationErrorDetail[] {
  if (!Array.isArray(value)) {
    return [];
  }

  const details: ValidationErrorDetail[] = [];

  for (const item of value) {
    if (!isRecord(item)) {
      continue;
    }

    const field = typeof item.field === 'string' ? item.field : '';
    const message = typeof item.message === 'string' ? item.message : '';
    const type = typeof item.type === 'string' ? item.type : undefined;

    if (field && message) {
      details.push({ field, message, type });
    }
  }

  return details;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}
