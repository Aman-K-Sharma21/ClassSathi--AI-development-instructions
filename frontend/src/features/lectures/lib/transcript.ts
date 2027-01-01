import type {
  LectureTranscript,
  LectureTranscriptSegment,
} from '../types';

export const TRANSCRIPT_STALE_TIME_MS = 5 * 60_000;

const LANGUAGE_LABELS: Record<string, string> = {
  en: 'English',
  hi: 'Hindi',
  as: 'Assamese',
};

export function getTranscriptLanguageLabel(
  language: string | null | undefined,
): string {
  const trimmed = language?.trim();

  if (!trimmed) {
    return 'Language not reported';
  }

  return LANGUAGE_LABELS[trimmed.toLowerCase()] ?? trimmed;
}

/** Format seconds as a fixed-width transcript timestamp, e.g. 00:01:25. */
export function formatTranscriptTimestamp(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return '00:00:00';
  }

  const totalSeconds = Math.floor(seconds);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const remainingSeconds = totalSeconds % 60;

  return [hours, minutes, remainingSeconds]
    .map((value) => String(value).padStart(2, '0'))
    .join(':');
}

export function formatTranscriptSegmentTime(
  segment: Pick<LectureTranscriptSegment, 'start_seconds' | 'end_seconds'>,
): string {
  const start = formatTranscriptTimestamp(segment.start_seconds);

  if (
    Number.isFinite(segment.end_seconds) &&
    segment.end_seconds > segment.start_seconds
  ) {
    return `${start} – ${formatTranscriptTimestamp(segment.end_seconds)}`;
  }

  return start;
}

export function isTranscriptTextEmpty(transcript: LectureTranscript): boolean {
  return transcript.text.trim().length === 0;
}

/**
 * Find the transcript segment that fully contains a source-reference range.
 * The backend validates note source references against one segment.
 */
export function findMatchingTranscriptSegmentIndex(
  segments: readonly LectureTranscriptSegment[],
  range: { start_seconds: number; end_seconds: number },
): number {
  if (
    !Number.isFinite(range.start_seconds) ||
    !Number.isFinite(range.end_seconds) ||
    range.end_seconds <= range.start_seconds
  ) {
    return -1;
  }

  return segments.findIndex(
    (segment) =>
      Number.isFinite(segment.start_seconds) &&
      Number.isFinite(segment.end_seconds) &&
      segment.start_seconds <= range.start_seconds &&
      range.end_seconds <= segment.end_seconds,
  );
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export interface TranscriptMatchRange {
  start: number;
  end: number;
}

export function findTranscriptMatches(
  text: string,
  query: string,
): TranscriptMatchRange[] {
  const needle = query.trim();

  if (!needle || !text) {
    return [];
  }

  const pattern = new RegExp(escapeRegExp(needle), 'gi');
  const ranges: TranscriptMatchRange[] = [];
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text)) !== null) {
    if (match[0].length === 0) {
      pattern.lastIndex += 1;
      continue;
    }

    ranges.push({
      start: match.index,
      end: match.index + match[0].length,
    });
  }

  return ranges;
}

export interface HighlightedTextPart {
  text: string;
  highlighted: boolean;
}

/** Split text into safe React text parts without using HTML strings. */
export function buildHighlightedParts(
  text: string,
  query: string,
): HighlightedTextPart[] {
  const ranges = findTranscriptMatches(text, query);

  if (ranges.length === 0) {
    return [{ text, highlighted: false }];
  }

  const parts: HighlightedTextPart[] = [];
  let cursor = 0;

  for (const range of ranges) {
    if (range.start > cursor) {
      parts.push({
        text: text.slice(cursor, range.start),
        highlighted: false,
      });
    }

    parts.push({
      text: text.slice(range.start, range.end),
      highlighted: true,
    });
    cursor = range.end;
  }

  if (cursor < text.length) {
    parts.push({ text: text.slice(cursor), highlighted: false });
  }

  return parts;
}

export function countTranscriptMatches(text: string, query: string): number {
  return findTranscriptMatches(text, query).length;
}

export function countTranscriptMatchesInSegments(
  segments: readonly LectureTranscriptSegment[],
  query: string,
): number {
  return segments.reduce(
    (total, segment) => total + countTranscriptMatches(segment.text, query),
    0,
  );
}

/**
 * Build clipboard text without timestamps. Segment text is separated by a
 * blank line for readability; continuous text is used when no segment text
 * exists.
 */
export function buildTranscriptCopyText(
  transcript: LectureTranscript,
): string {
  if (transcript.segments.length > 0) {
    const joinedSegments = transcript.segments
      .map((segment) => segment.text)
      .join('\n\n');

    if (joinedSegments.trim()) {
      return joinedSegments;
    }
  }

  return transcript.text;
}
