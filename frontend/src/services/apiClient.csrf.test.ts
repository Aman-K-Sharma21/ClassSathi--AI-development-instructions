import { describe, expect, it } from 'vitest';
import { CSRF_HEADER_NAME } from './apiClient';

describe('CSRF header name', () => {
  it('defaults to the backend default header name', () => {
    expect(CSRF_HEADER_NAME).toBe('X-CSRF-Token');
  });
});
