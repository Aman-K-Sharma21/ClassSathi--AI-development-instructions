/**
 * Central environment configuration for ClassSathi frontend.
 *
 * Reads Vite build-time env variables only. Never put secrets, API keys,
 * database URLs, or JWT signing keys here.
 */

const DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api/v1';

function normalizeBaseUrl(rawUrl: string | undefined): string {
  const trimmed = rawUrl?.trim();
  if (!trimmed) {
    return DEFAULT_API_BASE_URL;
  }
  return trimmed.replace(/\/+$/, '');
}

function parseBooleanFlag(value: string | undefined, fallback: boolean): boolean {
  if (value === undefined || value.trim() === '') {
    return fallback;
  }
  return value.trim().toLowerCase() === 'true';
}

export const env = {
  apiBaseUrl: normalizeBaseUrl(import.meta.env.VITE_API_BASE_URL),
  useMockData: parseBooleanFlag(import.meta.env.VITE_USE_MOCK_DATA, false),
} as const;

export type AppEnv = typeof env;
