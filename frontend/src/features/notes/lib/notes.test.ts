import { describe, expect, it } from 'vitest';
import { ApiError } from '@/lib/errors';
import {
  getNoteDetailError,
  getNoteGenerationError,
  getNotesListError,
  isExpectedNoteStatusUrl,
} from './notes';

const lectureId = '44444444-4444-4444-8444-444444444444';

function apiError(status: number, code: string, message = 'Server message') {
  return new ApiError({
    status,
    code,
    message,
    requestId: 'req_notes',
  });
}

describe('notes status URL validation', () => {
  it('accepts only the exact processing endpoint path for the lecture', () => {
    expect(
      isExpectedNoteStatusUrl(
        `/api/v1/lectures/${lectureId}/processing`,
        lectureId,
      ),
    ).toBe(true);
    expect(
      isExpectedNoteStatusUrl(
        `/api/v1/lectures/${lectureId}/notes`,
        lectureId,
      ),
    ).toBe(false);
    expect(
      isExpectedNoteStatusUrl(
        `http://localhost:8000/api/v1/lectures/${lectureId}/processing`,
        lectureId,
      ),
    ).toBe(false);
    expect(
      isExpectedNoteStatusUrl(
        `//evil.example/api/v1/lectures/${lectureId}/processing`,
        lectureId,
      ),
    ).toBe(false);
    expect(
      isExpectedNoteStatusUrl(
        `/api/v1/lectures/other/processing`,
        lectureId,
      ),
    ).toBe(false);
  });
});

describe('notes generation error messages', () => {
  it.each([
    [
      apiError(409, 'transcript_not_ready'),
      /A valid transcript is required/,
      false,
    ],
    [
      apiError(409, 'processing_in_progress'),
      /Lecture processing is already in progress/,
      false,
    ],
    [apiError(422, 'validation_error'), /could not accept this notes request/, false],
    [apiError(429, 'rate_limited'), /AI service is rate limited/, false],
    [apiError(502, 'bad_gateway'), /invalid response/, false],
    [apiError(503, 'provider_unavailable'), /temporarily unavailable/, false],
    [apiError(504, 'provider_timeout'), /timed out/, false],
    [apiError(404, 'not_found'), /lecture was not found/, false],
    [apiError(0, 'network_error'), /Could not reach ClassSathi/, true],
  ])(
    'maps status %s code %s to a clear message',
    (error, message, isUncertain) => {
      const result = getNoteGenerationError(error);
      expect(result.message).toMatch(message);
      expect(result.requestId).toBe('req_notes');
      expect(result.isUncertain).toBe(isUncertain);
    },
  );

  it('preserves the backend message for unknown server errors', () => {
    const result = getNoteGenerationError(
      apiError(500, 'internal_error', 'The notes operation failed.'),
    );
    expect(result.message).toBe('The notes operation failed.');
  });
});

describe('notes list and detail errors', () => {
  it('maps missing notes and notes details to clear messages', () => {
    expect(getNotesListError(apiError(404, 'not_found')).message).toBe(
      'Notes are not available for this lecture.',
    );
    expect(getNoteDetailError(apiError(404, 'not_found')).message).toMatch(
      /This note version was not found/,
    );
    expect(getNotesListError(new TypeError('Failed to fetch')).message).toBe(
      'Failed to fetch',
    );
  });
});
