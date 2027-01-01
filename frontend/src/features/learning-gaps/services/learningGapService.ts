import { apiClient } from '@/services/apiClient';
import { isRecord } from '@/lib/errors';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  DetectLearningGapsInput,
  LearningGap,
  LearningGapDetectionData,
  LearningGapListData,
  LearningGapListParams,
} from '../types';

function learningGapsPath(): string {
  return '/learning/gaps';
}

function detectPath(): string {
  return '/learning/gaps/detect';
}

function normalizeSubjectId(
  params: LearningGapListParams | DetectLearningGapsInput,
): string | undefined {
  return params.subjectId ?? params.subject_id;
}

function normalizeLectureId(input: DetectLearningGapsInput): string | undefined {
  return input.lectureId ?? input.lecture_id;
}

function parseLearningGap(value: unknown): LearningGap {
  if (
    !isRecord(value) ||
    typeof value.topic_key !== 'string' ||
    typeof value.topic_name !== 'string' ||
    (value.subject_id !== null && typeof value.subject_id !== 'string') ||
    typeof value.mastery_score !== 'number' ||
    !Number.isFinite(value.mastery_score) ||
    (value.classification !== 'weak' &&
      value.classification !== 'developing' &&
      value.classification !== 'strong' &&
      value.classification !== 'insufficient_evidence') ||
    typeof value.evidence_count !== 'number' ||
    !Number.isInteger(value.evidence_count) ||
    value.evidence_count < 0 ||
    (value.quiz_evidence_count !== null &&
      (typeof value.quiz_evidence_count !== 'number' ||
        !Number.isInteger(value.quiz_evidence_count) ||
        value.quiz_evidence_count < 0)) ||
    (value.flashcard_evidence_count !== null &&
      (typeof value.flashcard_evidence_count !== 'number' ||
        !Number.isInteger(value.flashcard_evidence_count) ||
        value.flashcard_evidence_count < 0)) ||
    (value.weak_reason !== null && typeof value.weak_reason !== 'string') ||
    (value.last_assessed_at !== null &&
      typeof value.last_assessed_at !== 'string')
  ) {
    throw new Error('The server returned an invalid learning gap.');
  }

  return {
    topic_key: value.topic_key,
    topic_name: value.topic_name,
    subject_id: value.subject_id,
    mastery_score: value.mastery_score,
    classification: value.classification,
    evidence_count: value.evidence_count,
    quiz_evidence_count: value.quiz_evidence_count,
    flashcard_evidence_count: value.flashcard_evidence_count,
    weak_reason: value.weak_reason,
    last_assessed_at: value.last_assessed_at,
  };
}

export function parseLearningGapListData(value: unknown): LearningGapListData {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    throw new Error('The server returned an invalid learning gap list.');
  }

  const pagination = value.pagination;
  if (
    !isRecord(pagination) ||
    typeof pagination.limit !== 'number' ||
    !Number.isInteger(pagination.limit) ||
    pagination.limit < 1 ||
    typeof pagination.offset !== 'number' ||
    !Number.isInteger(pagination.offset) ||
    pagination.offset < 0 ||
    typeof pagination.total !== 'number' ||
    !Number.isInteger(pagination.total) ||
    pagination.total < 0
  ) {
    throw new Error('The server returned invalid learning gap pagination.');
  }

  return {
    items: value.items.map(parseLearningGap),
    pagination: {
      limit: pagination.limit,
      offset: pagination.offset,
      total: pagination.total,
    },
  };
}

export function parseLearningGapDetectionData(
  value: unknown,
): LearningGapDetectionData {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    throw new Error('The server returned an invalid learning gap detection result.');
  }

  return {
    items: value.items.map(parseLearningGap),
  };
}

export async function listLearningGaps(
  params: LearningGapListParams,
  signal?: AbortSignal,
): Promise<LearningGapListData> {
  const subjectId = normalizeSubjectId(params);
  const query: Record<string, string | number> = {
    limit: params.limit,
    offset: params.offset,
  };
  if (subjectId) query.subject_id = subjectId;
  if (params.classification) query.classification = params.classification;

  const response = await apiClient.get<ApiSuccessResponse<unknown>>(
    learningGapsPath(),
    { query, signal },
  );

  return parseLearningGapListData(response.data);
}

export async function detectLearningGaps(
  input: DetectLearningGapsInput = {},
  signal?: AbortSignal,
): Promise<LearningGapDetectionData> {
  const subjectId = normalizeSubjectId(input);
  const lectureId = normalizeLectureId(input);
  const body: Record<string, string> = {};
  if (subjectId) body.subject_id = subjectId;
  if (lectureId) body.lecture_id = lectureId;

  const response = await apiClient.post<ApiSuccessResponse<unknown>>(
    detectPath(),
    Object.keys(body).length > 0 ? body : undefined,
    { signal },
  );

  return parseLearningGapDetectionData(response.data);
}