import { describe, expect, it } from 'vitest';
import type { LectureTranscript } from '../types';
import {
  buildHighlightedParts,
  buildTranscriptCopyText,
  countTranscriptMatches,
  countTranscriptMatchesInSegments,
  findMatchingTranscriptSegmentIndex,
  findTranscriptMatches,
  formatTranscriptSegmentTime,
  formatTranscriptTimestamp,
  getTranscriptLanguageLabel,
  isTranscriptTextEmpty,
} from './transcript';

const transcript: LectureTranscript = {
  id: '55555555-5555-4555-8555-555555555555',
  lecture_id: '44444444-4444-4444-8444-444444444444',
  language: 'en',
  text: 'Cells are the basic units of life.\nThey contain specialized structures.',
  segments: [
    {
      start_seconds: 0,
      end_seconds: 3.2,
      text: 'Cells are the basic units of life.',
    },
    {
      start_seconds: 3.2,
      end_seconds: 6.4,
      text: 'They contain specialized structures.',
    },
  ],
  created_at: '2026-12-28T12:00:00Z',
};

describe('transcript language labels', () => {
  it('maps English, Hindi and Assamese and keeps unknown values', () => {
    expect(getTranscriptLanguageLabel('en')).toBe('English');
    expect(getTranscriptLanguageLabel('hi')).toBe('Hindi');
    expect(getTranscriptLanguageLabel('as')).toBe('Assamese');
    expect(getTranscriptLanguageLabel('AS')).toBe('Assamese');
    expect(getTranscriptLanguageLabel('fr')).toBe('fr');
  });

  it('uses a safe fallback when language metadata is missing', () => {
    expect(getTranscriptLanguageLabel(null)).toBe('Language not reported');
    expect(getTranscriptLanguageLabel(undefined)).toBe('Language not reported');
    expect(getTranscriptLanguageLabel('   ')).toBe('Language not reported');
  });
});

describe('transcript timestamps', () => {
  it('formats timestamps as fixed-width HH:MM:SS values', () => {
    expect(formatTranscriptTimestamp(0)).toBe('00:00:00');
    expect(formatTranscriptTimestamp(85)).toBe('00:01:25');
    expect(formatTranscriptTimestamp(3661.9)).toBe('01:01:01');
    expect(formatTranscriptTimestamp(360000)).toBe('100:00:00');
  });

  it('handles invalid or negative timestamps safely', () => {
    expect(formatTranscriptTimestamp(-5)).toBe('00:00:00');
    expect(formatTranscriptTimestamp(Number.NaN)).toBe('00:00:00');
    expect(formatTranscriptTimestamp(Number.POSITIVE_INFINITY)).toBe(
      '00:00:00',
    );
  });

  it('shows a start and end range only when the end is useful', () => {
    expect(
      formatTranscriptSegmentTime({ start_seconds: 0, end_seconds: 3.2 }),
    ).toBe('00:00:00 – 00:00:03');
    expect(
      formatTranscriptSegmentTime({ start_seconds: 3.2, end_seconds: 6.4 }),
    ).toBe('00:00:03 – 00:00:06');
    expect(
      formatTranscriptSegmentTime({ start_seconds: 5, end_seconds: 5 }),
    ).toBe('00:00:05');
    expect(
      formatTranscriptSegmentTime({ start_seconds: 5, end_seconds: 2 }),
    ).toBe('00:00:05');
  });
});

describe('transcript copy text and empty checks', () => {
  it('joins segment text with readable line breaks and no timestamps', () => {
    const copyText = buildTranscriptCopyText(transcript);

    expect(copyText).toBe(
      'Cells are the basic units of life.\n\nThey contain specialized structures.',
    );
    expect(copyText).not.toMatch(/\d{2}:\d{2}:\d{2}/);
  });

  it('falls back to full text when segments are absent or empty', () => {
    expect(
      buildTranscriptCopyText({ ...transcript, segments: [] }),
    ).toBe(transcript.text);
    expect(
      buildTranscriptCopyText({
        ...transcript,
        segments: [{ start_seconds: 0, end_seconds: 1, text: '   ' }],
      }),
    ).toBe(transcript.text);
  });

  it('treats whitespace-only transcript text as empty', () => {
    expect(isTranscriptTextEmpty(transcript)).toBe(false);
    expect(
      isTranscriptTextEmpty({ ...transcript, text: '  \n\t  ' }),
    ).toBe(true);
  });
});

describe('transcript source reference matching', () => {
  it('finds the segment that fully contains a note source reference', () => {
    expect(
      findMatchingTranscriptSegmentIndex(transcript.segments, {
        start_seconds: 0,
        end_seconds: 3,
      }),
    ).toBe(0);
    expect(
      findMatchingTranscriptSegmentIndex(transcript.segments, {
        start_seconds: 3.2,
        end_seconds: 6.4,
      }),
    ).toBe(1);
    expect(
      findMatchingTranscriptSegmentIndex(transcript.segments, {
        start_seconds: 2,
        end_seconds: 5,
      }),
    ).toBe(-1);
    expect(
      findMatchingTranscriptSegmentIndex([], {
        start_seconds: 0,
        end_seconds: 1,
      }),
    ).toBe(-1);
    expect(
      findMatchingTranscriptSegmentIndex(transcript.segments, {
        start_seconds: 5,
        end_seconds: 2,
      }),
    ).toBe(-1);
  });
});

describe('transcript search and safe highlighting', () => {
  it('finds case-insensitive matches without changing the original text', () => {
    const text = 'Cells are cells. CELLS need energy.';

    expect(findTranscriptMatches(text, 'cell')).toEqual([
      { start: 0, end: 4 },
      { start: 10, end: 14 },
      { start: 17, end: 21 },
    ]);
    expect(countTranscriptMatches(text, 'CELLS')).toBe(3);
    expect(countTranscriptMatches(text, '   ')).toBe(0);
  });

  it('treats search text literally, including regex symbols', () => {
    const text = 'Use a.b, not axb. Also (test) and [x].';

    expect(countTranscriptMatches(text, 'a.b')).toBe(1);
    expect(countTranscriptMatches(text, '(test)')).toBe(1);
    expect(countTranscriptMatches(text, '[x]')).toBe(1);
  });

  it('counts matches across all displayed segments', () => {
    expect(countTranscriptMatchesInSegments(transcript.segments, 'the')).toBe(
      2,
    );
    expect(
      countTranscriptMatchesInSegments(transcript.segments, 'CELLS'),
    ).toBe(1);
  });

  it('builds highlighted parts that reconstruct the original text', () => {
    const text = 'Cells are the basic cells of life.';
    const parts = buildHighlightedParts(text, 'cells');

    expect(parts).toEqual([
      { text: 'Cells', highlighted: true },
      { text: ' are the basic ', highlighted: false },
      { text: 'cells', highlighted: true },
      { text: ' of life.', highlighted: false },
    ]);
    expect(parts.map((part) => part.text).join('')).toBe(text);
  });

  it('returns one unhighlighted part when the query is empty or has no match', () => {
    expect(buildHighlightedParts('Plain text', '')).toEqual([
      { text: 'Plain text', highlighted: false },
    ]);
    expect(buildHighlightedParts('Plain text', 'missing')).toEqual([
      { text: 'Plain text', highlighted: false },
    ]);
  });
});
