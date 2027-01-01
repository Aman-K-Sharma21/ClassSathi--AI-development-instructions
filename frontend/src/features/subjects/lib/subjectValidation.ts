import type {
  CreateSubjectInput,
  Subject,
  UpdateSubjectInput,
} from '../types';

export const SUBJECT_NAME_MAX_LENGTH = 120;
export const SUBJECT_DESCRIPTION_MAX_LENGTH = 5000;

export interface SubjectColorOption {
  label: string;
  value: string;
}

export const SUBJECT_COLOR_PALETTE: readonly SubjectColorOption[] = [
  { label: 'Indigo', value: '#6366F1' },
  { label: 'Violet', value: '#8B5CF6' },
  { label: 'Teal', value: '#14B8A6' },
  { label: 'Emerald', value: '#10B981' },
  { label: 'Amber', value: '#F59E0B' },
  { label: 'Rose', value: '#F43F5E' },
  { label: 'Sky', value: '#0EA5E9' },
  { label: 'Slate', value: '#64748B' },
];

const HEX_COLOR_PATTERN = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;

export interface SubjectFormValues {
  name: string;
  description: string;
  color: string | null;
}

export interface SubjectFieldErrors {
  name?: string;
  description?: string;
}

export function countSubjectCharacters(value: string): number {
  return Array.from(value).length;
}

export function validateSubjectName(value: string): string | null {
  const name = value.trim();

  if (!name) {
    return 'Enter a subject name.';
  }

  if (countSubjectCharacters(name) > SUBJECT_NAME_MAX_LENGTH) {
    return `Subject name must be ${SUBJECT_NAME_MAX_LENGTH} characters or fewer.`;
  }

  return null;
}

export function validateSubjectDescription(value: string): string | null {
  if (
    countSubjectCharacters(value.trim()) > SUBJECT_DESCRIPTION_MAX_LENGTH
  ) {
    return `Description must be ${SUBJECT_DESCRIPTION_MAX_LENGTH.toLocaleString('en-US')} characters or fewer.`;
  }

  return null;
}

export function normalizeSubjectDescription(value: string): string | null {
  const trimmed = value.trim();
  return trimmed || null;
}

export function normalizeSubjectColor(value: string | null): string | null {
  if (value === null) {
    return null;
  }

  const trimmed = value.trim();
  return trimmed || null;
}

export function isHexSubjectColor(
  value: string | null | undefined,
): value is string {
  return Boolean(value && HEX_COLOR_PATTERN.test(value.trim()));
}

export function getSubjectAccentColor(
  color: string | null | undefined,
): string {
  return isHexSubjectColor(color) ? color.trim() : 'var(--primary)';
}

export function getSubjectColorOptions(
  currentColor: string | null | undefined,
): SubjectColorOption[] {
  const options = [...SUBJECT_COLOR_PALETTE];

  if (isHexSubjectColor(currentColor)) {
    const normalized = currentColor.trim();
    const exists = options.some(
      (option) => option.value.toLowerCase() === normalized.toLowerCase(),
    );

    if (!exists) {
      options.unshift({ label: 'Current colour', value: normalized });
    }
  }

  return options;
}

export function buildCreateSubjectInput(
  values: SubjectFormValues,
): CreateSubjectInput {
  return {
    name: values.name.trim(),
    description: normalizeSubjectDescription(values.description),
    color: normalizeSubjectColor(values.color),
  };
}

/** Return only the fields whose normalized value differs from the subject. */
export function buildUpdateSubjectChanges(
  subject: Subject,
  values: SubjectFormValues,
): UpdateSubjectInput {
  const changes: UpdateSubjectInput = {};
  const name = values.name.trim();
  const description = normalizeSubjectDescription(values.description);
  const color = normalizeSubjectColor(values.color);

  if (name !== subject.name) {
    changes.name = name;
  }

  if (description !== subject.description) {
    changes.description = description;
  }

  if (color !== subject.color) {
    changes.color = color;
  }

  return changes;
}
