import { isApiError } from '@/lib/errors';

export const LEARNING_GAPS_PAGE_SIZE = 20;

export const LEARNING_GAP_CLASSIFICATIONS = [
  'weak',
  'developing',
  'strong',
  'insufficient_evidence',
] as const;

export const LEARNING_GAP_CLASSIFICATION_LABELS: Record<string, string> = {
  weak: 'Weak',
  developing: 'Developing',
  strong: 'Strong',
  insufficient_evidence: 'Insufficient evidence',
};

export function learningGapClassificationColor(
  classification: string,
): string {
  if (classification === 'weak') {
    return 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300';
  }
  if (classification === 'developing') {
    return 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300';
  }
  if (classification === 'strong') {
    return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
  }
  return 'border-border bg-muted text-muted-foreground';
}

export function formatLearningGapWeakReason(reason: string | null): string {
  if (!reason) return '';
  return reason.replace(/_/g, ' ');
}

export function getLearningGapErrorMessage(error: unknown): string {
  if (!isApiError(error)) {
    return 'The learning gap request failed. Please try again.';
  }
  if (error.status === 401) return 'Sign in again to view learning gaps.';
  if (error.status === 403) return 'You do not have permission to view these learning gaps.';
  if (error.status === 404) return 'The requested subject or lecture was not found.';
  if (error.status === 422) return 'The learning gap request was invalid. Check the filters and try again.';
  if (error.status === 429) return 'Too many requests. Wait a moment and try again.';
  if (error.status === 503) return 'The learning gap service is temporarily unavailable.';
  if (error.status >= 500) return 'The learning gap service failed. Please try again.';
  if (error.status === 0) return 'Could not connect to the ClassSathi API. Check your connection.';
  return error.message || 'The learning gap request failed.';
}

const LECTURE_TOPIC_PREFIX = 'lecture:';
const HEX_LECTURE_ID_PATTERN = /^[0-9a-f]{32}$/i;
const FORMATTED_UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function lectureIdFromTopicKey(topicKey: string): string | null {
  if (typeof topicKey !== 'string' || !topicKey.startsWith(LECTURE_TOPIC_PREFIX)) {
    return null;
  }
  const raw = topicKey.slice(LECTURE_TOPIC_PREFIX.length);
  if (HEX_LECTURE_ID_PATTERN.test(raw)) {
    const id = raw.toLowerCase();
    return `${id.slice(0, 8)}-${id.slice(8, 12)}-${id.slice(12, 16)}-${id.slice(16, 20)}-${id.slice(20, 32)}`;
  }
  if (FORMATTED_UUID_PATTERN.test(raw)) {
    return raw.toLowerCase();
  }
  return null;
}