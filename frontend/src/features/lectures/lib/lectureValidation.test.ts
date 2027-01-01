import { describe, expect, it } from 'vitest';
import {
  buildCreateLectureInput,
  buildUpdateLectureChanges,
  formatRecordedAtForInput,
  isLectureProcessingActive,
  parseRecordedAtInput,
  validateLectureDescription,
  validateLectureRecordedAt,
  validateLectureTitle,
} from './lectureValidation';
import type { Lecture, LectureProcessingStatus } from '../types';

const subjectId = '11111111-1111-4111-8111-111111111111';
const localRecordedInput = '2026-12-23T14:30';
const recordedIso = new Date(2026, 11, 23, 14, 30, 0, 0).toISOString();
const invalidDateMessage = 'Enter a valid recording date and time.';

const lecture: Lecture = {
  id: '44444444-4444-4444-8444-444444444444',
  subject_id: subjectId,
  title: 'Cell structure',
  description: 'Week 1 overview',
  recorded_at: recordedIso,
  processing_status: 'awaiting_upload',
  created_at: '2026-12-24T10:05:00Z',
  updated_at: '2026-12-24T10:05:00Z',
};

describe('lecture processing states', () => {
  it('treats only active backend statuses as processing-active', () => {
    const activeStatuses: LectureProcessingStatus[] = [
      'queued',
      'transcribing',
      'generating_notes',
      'indexing',
    ];
    const editableStatuses: LectureProcessingStatus[] = [
      'awaiting_upload',
      'ready',
      'failed',
    ];

    for (const status of activeStatuses) {
      expect(isLectureProcessingActive(status)).toBe(true);
    }

    for (const status of editableStatuses) {
      expect(isLectureProcessingActive(status)).toBe(false);
    }
  });
});

describe('lecture validation', () => {
  it('rejects blank and overlong titles after trimming', () => {
    expect(validateLectureTitle('')).toBe('Enter a lecture title.');
    expect(validateLectureTitle('   ')).toBe('Enter a lecture title.');
    expect(validateLectureTitle('x'.repeat(201))).toBe(
      'Lecture title must be 200 characters or fewer.',
    );
  });

  it('accepts trimmed titles within the 200 character backend limit', () => {
    expect(validateLectureTitle('  Cell structure  ')).toBeNull();
    expect(validateLectureTitle('x'.repeat(200))).toBeNull();
    expect(validateLectureTitle(`  ${'x'.repeat(200)}  `)).toBeNull();
  });

  it('validates the raw description length used by the backend', () => {
    expect(validateLectureDescription('')).toBeNull();
    expect(validateLectureDescription('x'.repeat(5000))).toBeNull();
    expect(validateLectureDescription('   ')).toBeNull();
    expect(validateLectureDescription('x'.repeat(5001))).toBe(
      'Description must be 5,000 characters or fewer.',
    );
  });

  it('accepts an empty recording date and converts local input to UTC', () => {
    expect(parseRecordedAtInput('')).toEqual({
      value: null,
      error: null,
    });
    expect(validateLectureRecordedAt('   ')).toBeNull();

    const parsed = parseRecordedAtInput(localRecordedInput);

    expect(parsed.error).toBeNull();
    expect(parsed.value).toBe(recordedIso);
    expect(parsed.value?.endsWith('Z')).toBe(true);
    expect(validateLectureRecordedAt(localRecordedInput)).toBeNull();
  });

  it('rejects malformed, missing, and impossible recording dates', () => {
    for (const value of [
      'not-a-date',
      '2026-12-23',
      '2026-02-30T10:00',
      '2026-13-01T10:00',
      '2026-12-23T25:00',
      '2026-12-23T10:61',
    ]) {
      expect(parseRecordedAtInput(value)).toEqual({
        value: null,
        error: invalidDateMessage,
      });
      expect(validateLectureRecordedAt(value)).toBe(invalidDateMessage);
    }
  });

  it('formats a UTC timestamp back into the local datetime-local input', () => {
    expect(formatRecordedAtForInput(recordedIso)).toBe(
      localRecordedInput,
    );
    expect(formatRecordedAtForInput(null)).toBe('');
    expect(formatRecordedAtForInput('not-a-date')).toBe('');
  });
});

describe('lecture payload builders', () => {
  it('builds a create payload with trimmed values and explicit null options', () => {
    expect(
      buildCreateLectureInput({
        title: '  Cell structure  ',
        description: '  Week 1 overview  ',
        recordedAt: localRecordedInput,
      }),
    ).toEqual({
      title: 'Cell structure',
      description: 'Week 1 overview',
      recorded_at: recordedIso,
    });

    expect(
      buildCreateLectureInput({
        title: '  Cell structure  ',
        description: '   ',
        recordedAt: '',
      }),
    ).toEqual({
      title: 'Cell structure',
      description: null,
      recorded_at: null,
    });
  });

  it('returns no update fields when the form values match the lecture', () => {
    expect(
      buildUpdateLectureChanges(lecture, {
        title: 'Cell structure',
        description: 'Week 1 overview',
        recordedAt: localRecordedInput,
      }),
    ).toEqual({});
  });

  it('sends only changed fields and keeps null for cleared values', () => {
    expect(
      buildUpdateLectureChanges(lecture, {
        title: '  Cell structure and function  ',
        description: 'Week 1 overview',
        recordedAt: localRecordedInput,
      }),
    ).toEqual({ title: 'Cell structure and function' });

    expect(
      buildUpdateLectureChanges(lecture, {
        title: 'Cell structure',
        description: '   ',
        recordedAt: '',
      }),
    ).toEqual({ description: null, recorded_at: null });
  });

  it('keeps a recording timestamp with seconds out of the payload when the input is unchanged', () => {
    const lectureWithSeconds: Lecture = {
      ...lecture,
      recorded_at: '2026-12-23T09:00:37.500Z',
    };
    const initialInput = formatRecordedAtForInput(
      lectureWithSeconds.recorded_at,
    );

    expect(
      buildUpdateLectureChanges(lectureWithSeconds, {
        title: lectureWithSeconds.title,
        description: lectureWithSeconds.description ?? '',
        recordedAt: initialInput,
      }),
    ).toEqual({});

    const changedInput = '2026-12-24T08:15';
    const changedIso = new Date(2026, 11, 24, 8, 15, 0, 0).toISOString();

    expect(
      buildUpdateLectureChanges(lectureWithSeconds, {
        title: lectureWithSeconds.title,
        description: lectureWithSeconds.description ?? '',
        recordedAt: changedInput,
      }),
    ).toEqual({ recorded_at: changedIso });
  });
});
