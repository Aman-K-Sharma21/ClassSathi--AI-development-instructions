import type {
  CreateLectureInput,
  Lecture,
  LectureProcessingStatus,
  UpdateLectureInput,
} from '../types';

export const LECTURE_TITLE_MAX_LENGTH = 200;
export const LECTURE_DESCRIPTION_MAX_LENGTH = 5000;

export const PROCESSING_EDIT_MESSAGE =
  'Editing is temporarily unavailable because this lecture is being processed. Wait for processing to finish, then try again.';
export const PROCESSING_LOCK_HINT =
  'Editing is paused while this lecture is being processed.';

export const ACTIVE_LECTURE_PROCESSING_STATUSES: readonly LectureProcessingStatus[] =
  ['queued', 'transcribing', 'generating_notes', 'indexing'];

const LOCAL_DATE_TIME_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/;
const INVALID_RECORDED_AT_MESSAGE =
  'Enter a valid recording date and time.';

export interface LectureFormValues {
  title: string;
  description: string;
  recordedAt: string;
}

export interface LectureFieldErrors {
  title?: string;
  description?: string;
  recordedAt?: string;
}

export interface ParsedRecordedAt {
  value: string | null;
  error: string | null;
}

export function isLectureProcessingActive(
  status: LectureProcessingStatus,
): boolean {
  return ACTIVE_LECTURE_PROCESSING_STATUSES.includes(status);
}

export function countLectureCharacters(value: string): number {
  return Array.from(value).length;
}

export function validateLectureTitle(value: string): string | null {
  const title = value.trim();

  if (!title) {
    return 'Enter a lecture title.';
  }

  if (countLectureCharacters(title) > LECTURE_TITLE_MAX_LENGTH) {
    return `Lecture title must be ${LECTURE_TITLE_MAX_LENGTH} characters or fewer.`;
  }

  return null;
}

/** The backend checks max_length before trimming this optional value. */
export function validateLectureDescription(value: string): string | null {
  if (
    countLectureCharacters(value) > LECTURE_DESCRIPTION_MAX_LENGTH
  ) {
    return `Description must be ${LECTURE_DESCRIPTION_MAX_LENGTH.toLocaleString('en-US')} characters or fewer.`;
  }

  return null;
}

export function normalizeLectureDescription(value: string): string | null {
  const trimmed = value.trim();
  return trimmed || null;
}

function invalidRecordedAt(): ParsedRecordedAt {
  return { value: null, error: INVALID_RECORDED_AT_MESSAGE };
}

/**
 * Convert a local datetime-local value into the UTC timestamp the API needs.
 * An empty value is valid and means "no recording date".
 */
export function parseRecordedAtInput(value: string): ParsedRecordedAt {
  const trimmed = value.trim();

  if (!trimmed) {
    return { value: null, error: null };
  }

  const match = LOCAL_DATE_TIME_PATTERN.exec(trimmed);

  if (!match) {
    return invalidRecordedAt();
  }

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] ? Number(match[6]) : 0;

  if (
    year < 1 ||
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > 31 ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    return invalidRecordedAt();
  }

  const date = new Date(0);
  date.setFullYear(year, month - 1, day);
  date.setHours(hour, minute, second, 0);

  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day ||
    date.getHours() !== hour ||
    date.getMinutes() !== minute ||
    date.getSeconds() !== second
  ) {
    return invalidRecordedAt();
  }

  return { value: date.toISOString(), error: null };
}

export function validateLectureRecordedAt(value: string): string | null {
  return parseRecordedAtInput(value).error;
}

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

/** Format a UTC timestamp as the local datetime-local input value. */
export function formatRecordedAtForInput(
  value: string | null | undefined,
): string {
  if (!value) {
    return '';
  }

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return '';
  }

  return `${String(date.getFullYear()).padStart(4, '0')}-${pad(
    date.getMonth() + 1,
  )}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(
    date.getMinutes(),
  )}`;
}

export function buildCreateLectureInput(
  values: LectureFormValues,
): CreateLectureInput {
  const recordedAt = parseRecordedAtInput(values.recordedAt);

  return {
    title: values.title.trim(),
    description: normalizeLectureDescription(values.description),
    recorded_at: recordedAt.value,
  };
}

/**
 * Return only the fields whose normalized value differs from the lecture.
 * Call this after the form validation passes.
 */
export function buildUpdateLectureChanges(
  lecture: Lecture,
  values: LectureFormValues,
): UpdateLectureInput {
  const changes: UpdateLectureInput = {};
  const title = values.title.trim();
  const description = normalizeLectureDescription(values.description);

  if (title !== lecture.title) {
    changes.title = title;
  }

  if (description !== lecture.description) {
    changes.description = description;
  }

  const initialRecordedAtInput = formatRecordedAtForInput(
    lecture.recorded_at,
  );

  if (values.recordedAt !== initialRecordedAtInput) {
    const recordedAt = parseRecordedAtInput(values.recordedAt);

    if (recordedAt.error) {
      throw new Error(recordedAt.error);
    }

    changes.recorded_at = recordedAt.value;
  }

  return changes;
}
