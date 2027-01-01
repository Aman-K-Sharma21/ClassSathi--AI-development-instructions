import { describe, expect, it } from 'vitest';
import {
  buildCreateSubjectInput,
  buildUpdateSubjectChanges,
  getSubjectAccentColor,
  getSubjectColorOptions,
  isHexSubjectColor,
  validateSubjectDescription,
  validateSubjectName,
} from './subjectValidation';
import type { Subject } from '../types';

const subject: Subject = {
  id: '11111111-1111-4111-8111-111111111111',
  name: 'Biology',
  description: 'Cell biology',
  color: '#14B8A6',
  created_at: '2026-12-24T10:00:00Z',
  updated_at: '2026-12-24T10:00:00Z',
};

describe('subject validation', () => {
  it('rejects blank and overlong names', () => {
    expect(validateSubjectName('')).toBe('Enter a subject name.');
    expect(validateSubjectName('   ')).toBe('Enter a subject name.');
    expect(validateSubjectName('x'.repeat(121))).toBe(
      'Subject name must be 120 characters or fewer.',
    );
  });

  it('accepts trimmed names within the limit', () => {
    expect(validateSubjectName('  Biology  ')).toBeNull();
    expect(validateSubjectName('x'.repeat(120))).toBeNull();
  });

  it('validates the description length after trimming', () => {
    expect(validateSubjectDescription('')).toBeNull();
    expect(validateSubjectDescription('x'.repeat(5000))).toBeNull();
    expect(validateSubjectDescription('x'.repeat(5001))).toBe(
      'Description must be 5,000 characters or fewer.',
    );
    expect(validateSubjectDescription(`  ${'x'.repeat(5000)}  `)).toBeNull();
  });
});

describe('subject payload builders', () => {
  it('trims create values and turns blank options into null', () => {
    expect(
      buildCreateSubjectInput({
        name: '  Cell Biology  ',
        description: '  Cells and tissues  ',
        color: '#14B8A6',
      }),
    ).toEqual({
      name: 'Cell Biology',
      description: 'Cells and tissues',
      color: '#14B8A6',
    });

    expect(
      buildCreateSubjectInput({
        name: 'Biology',
        description: '   ',
        color: null,
      }),
    ).toEqual({
      name: 'Biology',
      description: null,
      color: null,
    });
  });

  it('returns no update fields when values match the subject', () => {
    expect(
      buildUpdateSubjectChanges(subject, {
        name: 'Biology',
        description: 'Cell biology',
        color: '#14B8A6',
      }),
    ).toEqual({});
  });

  it('sends only changed fields and keeps null for cleared values', () => {
    expect(
      buildUpdateSubjectChanges(subject, {
        name: '  Cell Biology  ',
        description: 'Cell biology',
        color: '#14B8A6',
      }),
    ).toEqual({ name: 'Cell Biology' });

    expect(
      buildUpdateSubjectChanges(subject, {
        name: 'Biology',
        description: '   ',
        color: null,
      }),
    ).toEqual({ description: null, color: null });

    expect(
      buildUpdateSubjectChanges(
        { ...subject, description: null, color: null },
        {
          name: 'Biology',
          description: 'New notes',
          color: '#6366F1',
        },
      ),
    ).toEqual({ description: 'New notes', color: '#6366F1' });
  });
});

describe('subject colours', () => {
  it('accepts safe hex colours and falls back for other values', () => {
    expect(isHexSubjectColor('#14B8A6')).toBe(true);
    expect(isHexSubjectColor('#abc')).toBe(true);
    expect(isHexSubjectColor('teal')).toBe(false);
    expect(isHexSubjectColor(null)).toBe(false);

    expect(getSubjectAccentColor('#14B8A6')).toBe('#14B8A6');
    expect(getSubjectAccentColor('not-a-colour')).toBe('var(--primary)');
    expect(getSubjectAccentColor(null)).toBe('var(--primary)');
  });

  it('keeps a custom current hex colour as an option', () => {
    const paletteOnly = getSubjectColorOptions('#14B8A6');
    expect(paletteOnly.some((option) => option.value === '#14B8A6')).toBe(true);
    expect(paletteOnly.some((option) => option.label === 'Current colour')).toBe(
      false,
    );

    const withCustom = getSubjectColorOptions('#123456');
    expect(withCustom[0]).toEqual({
      label: 'Current colour',
      value: '#123456',
    });
  });
});
