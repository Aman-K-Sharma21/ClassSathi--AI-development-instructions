import { describe, expect, it, vi } from 'vitest';
import {
  countCharacters,
  detectTimezone,
  getLogoutWarning,
  getRedirectTarget,
  validateEmail,
} from './utils';

describe('validateEmail', () => {
  it('rejects a blank email', () => {
    expect(validateEmail('')).toBe('Enter your email address.');
    expect(validateEmail('   ')).toBe('Enter your email address.');
  });

  it('rejects a malformed email', () => {
    expect(validateEmail('not-an-email')).toBe('Enter a valid email address.');
    expect(validateEmail('student@example')).toBe(
      'Enter a valid email address.',
    );
  });

  it('rejects an email longer than 320 characters', () => {
    const email = `${'a'.repeat(315)}@example.com`;

    expect(validateEmail(email)).toBe(
      'Email address must be 320 characters or fewer.',
    );
  });

  it('accepts a valid email and ignores surrounding spaces', () => {
    expect(validateEmail('  student@example.edu  ')).toBeNull();
  });
});

describe('countCharacters', () => {
  it('counts Unicode code points like the backend', () => {
    expect(countCharacters('abc')).toBe(3);
    expect(countCharacters('π🚀')).toBe(2);
    expect(countCharacters('  a  ')).toBe(5);
  });
});

describe('detectTimezone', () => {
  it('falls back to UTC when the browser timezone cannot be read', () => {
    const spy = vi
      .spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockImplementation(() => {
        throw new Error('Unavailable');
      });

    expect(detectTimezone()).toBe('UTC');
    spy.mockRestore();
  });
});

describe('getRedirectTarget', () => {
  it('returns a safe in-app path with search and hash', () => {
    expect(
      getRedirectTarget({
        from: {
          pathname: '/lectures/abc/notes',
          search: '?tab=summary',
          hash: '#definitions',
        },
      }),
    ).toBe('/lectures/abc/notes?tab=summary#definitions');
  });

  it('rejects missing or unsafe redirect state', () => {
    expect(getRedirectTarget(null)).toBeNull();
    expect(getRedirectTarget({})).toBeNull();
    expect(getRedirectTarget({ from: { pathname: 'https://evil.example' } })).toBeNull();
    expect(getRedirectTarget({ from: { pathname: '//evil.example' } })).toBeNull();
    expect(getRedirectTarget({ from: { pathname: '/login' } })).toBeNull();
    expect(getRedirectTarget({ from: { pathname: '/register' } })).toBeNull();
  });

  it('drops malformed search and hash values', () => {
    expect(
      getRedirectTarget({
        from: {
          pathname: '/dashboard',
          search: 'tab=ignored',
          hash: 'ignored',
        },
      }),
    ).toBe('/dashboard');
  });
});

describe('getLogoutWarning', () => {
  it('returns only a non-empty warning string', () => {
    expect(getLogoutWarning({ logoutWarning: 'Session still active' })).toBe(
      'Session still active',
    );
    expect(getLogoutWarning({ logoutWarning: '' })).toBeNull();
    expect(getLogoutWarning(null)).toBeNull();
  });
});
