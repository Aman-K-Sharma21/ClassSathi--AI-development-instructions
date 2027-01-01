import { isRecord } from '@/lib/errors';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateEmail(value: string): string | null {
  const email = value.trim();

  if (!email) {
    return 'Enter your email address.';
  }

  if (email.length > 320) {
    return 'Email address must be 320 characters or fewer.';
  }

  if (!EMAIL_PATTERN.test(email)) {
    return 'Enter a valid email address.';
  }

  return null;
}

/** Count characters as code points, matching the backend password rules. */
export function countCharacters(value: string): number {
  return Array.from(value).length;
}

export function detectTimezone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone?.trim();
    return zone || 'UTC';
  } catch {
    return 'UTC';
  }
}

/** Return a safe in-app path saved by a protected route redirect. */
export function getRedirectTarget(state: unknown): string | null {
  if (!isRecord(state) || !isRecord(state.from)) {
    return null;
  }

  const from = state.from;
  const pathname = typeof from.pathname === 'string' ? from.pathname : '';

  if (
    !pathname.startsWith('/') ||
    pathname.startsWith('//') ||
    pathname === '/login' ||
    pathname === '/register'
  ) {
    return null;
  }

  const search =
    typeof from.search === 'string' && from.search.startsWith('?')
      ? from.search
      : '';
  const hash =
    typeof from.hash === 'string' && from.hash.startsWith('#') ? from.hash : '';

  return `${pathname}${search}${hash}`;
}

export function getLogoutWarning(state: unknown): string | null {
  if (!isRecord(state)) {
    return null;
  }

  return typeof state.logoutWarning === 'string' && state.logoutWarning
    ? state.logoutWarning
    : null;
}
