import { env } from '../../../config/env';
import { apiClient, ApiError } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import {
  MOCK_LECTURES,
  MOCK_PROCESSING_STATES,
  MOCK_TRANSCRIPTS,
} from '../mocks/lectures.mock';
import type {
  CreateLecturePayload,
  Lecture,
  LectureProcessingState,
  LectureTranscript,
  LectureUploadAcceptedData,
  UpdateLecturePayload,
} from '../types';

/**
 * Typed Lecture, audio upload, processing status, and transcript service
 * matching docs/api-contract.md Section 5.
 * Uses Teammate 1's shared apiClient exclusively.
 */

let mockLecturesStore: Lecture[] = MOCK_LECTURES.map((l) => ({ ...l }));
const mockProcessingStore: Record<string, LectureProcessingState> = {
  ...MOCK_PROCESSING_STATES,
};

function createMockId(): UUID {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mock-lec-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

export const lectureService = {
  async listBySubject(
    subjectId: UUID,
    params: PaginationParams = {},
  ): Promise<PaginatedData<Lecture>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      const matching = mockLecturesStore.filter((l) => l.subject_id === subjectId);
      return {
        items: matching.slice(offset, offset + limit).map((l) => ({ ...l })),
        pagination: {
          limit,
          offset,
          total: matching.length,
        },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<Lecture>>>(
      `/subjects/${subjectId}/lectures`,
      { query: { limit: params.limit, offset: params.offset } },
    );
    return res.data;
  },

  async create(subjectId: UUID, payload: CreateLecturePayload): Promise<Lecture> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      const id = createMockId();
      const created: Lecture = {
        id,
        subject_id: subjectId,
        title: payload.title.trim(),
        description: payload.description?.trim() || null,
        recorded_at: payload.recorded_at ?? null,
        processing_status: 'awaiting_upload',
        created_at: now,
        updated_at: now,
      };
      mockLecturesStore = [created, ...mockLecturesStore];
      mockProcessingStore[id] = {
        lecture_id: id,
        processing_status: 'awaiting_upload',
        processing_stage: 'awaiting_upload',
        processing_attempt: 0,
        processing_updated_at: now,
        error: null,
      };
      return { ...created };
    }

    const res = await apiClient.post<ApiSuccessResponse<Lecture>>(
      `/subjects/${subjectId}/lectures`,
      payload,
    );
    return res.data;
  },

  async getById(lectureId: UUID): Promise<Lecture> {
    if (env.useMockData) {
      const found = mockLecturesStore.find((l) => l.id === lectureId);
      if (!found) {
        throw new ApiError(404, {
          code: 'not_found',
          message: 'Lecture not found in mock demo data.',
        });
      }
      return { ...found };
    }

    const res = await apiClient.get<ApiSuccessResponse<Lecture>>(
      `/lectures/${lectureId}`,
    );
    return res.data;
  },

  async update(lectureId: UUID, payload: UpdateLecturePayload): Promise<Lecture> {
    if (env.useMockData) {
      const idx = mockLecturesStore.findIndex((l) => l.id === lectureId);
      if (idx === -1) {
        throw new ApiError(404, {
          code: 'not_found',
          message: 'Lecture not found in mock demo data.',
        });
      }
      const existing = mockLecturesStore[idx];
      const updated: Lecture = {
        ...existing,
        title: payload.title !== undefined ? payload.title.trim() : existing.title,
        description:
          payload.description !== undefined
            ? payload.description?.trim() || null
            : existing.description,
        recorded_at:
          payload.recorded_at !== undefined ? payload.recorded_at : existing.recorded_at,
        updated_at: new Date().toISOString(),
      };
      mockLecturesStore = [
        ...mockLecturesStore.slice(0, idx),
        updated,
        ...mockLecturesStore.slice(idx + 1),
      ];
      return { ...updated };
    }

    const res = await apiClient.patch<ApiSuccessResponse<Lecture>>(
      `/lectures/${lectureId}`,
      payload,
    );
    return res.data;
  },

  async remove(lectureId: UUID): Promise<void> {
    if (env.useMockData) {
      mockLecturesStore = mockLecturesStore.filter((l) => l.id !== lectureId);
      delete mockProcessingStore[lectureId];
      return;
    }

    await apiClient.delete<void>(`/lectures/${lectureId}`);
  },

  async uploadAudio(lectureId: UUID, file: File): Promise<LectureUploadAcceptedData> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      mockLecturesStore = mockLecturesStore.map((l) =>
        l.id === lectureId
          ? { ...l, processing_status: 'queued', updated_at: now }
          : l,
      );
      mockProcessingStore[lectureId] = {
        lecture_id: lectureId,
        processing_status: 'queued',
        processing_stage: 'queued',
        processing_attempt:
          (mockProcessingStore[lectureId]?.processing_attempt ?? 0) + 1,
        processing_updated_at: now,
        error: null,
      };
      return {
        lecture_id: lectureId,
        processing_status: 'queued',
        processing_stage: 'queued',
        processing_attempt: mockProcessingStore[lectureId].processing_attempt,
        status_url: `/api/v1/lectures/${lectureId}/processing`,
      };
    }

    const formData = new FormData();
    formData.append('file', file);

    const res = await apiClient.post<ApiSuccessResponse<LectureUploadAcceptedData>>(
      `/lectures/${lectureId}/audio`,
      formData,
    );
    return res.data;
  },

  async getProcessingStatus(lectureId: UUID): Promise<LectureProcessingState> {
    if (env.useMockData) {
      const existing = mockProcessingStore[lectureId];
      if (existing) {
        return { ...existing };
      }
      const lecture = mockLecturesStore.find((l) => l.id === lectureId);
      return {
        lecture_id: lectureId,
        processing_status: lecture?.processing_status ?? 'awaiting_upload',
        processing_stage: lecture?.processing_status ?? 'awaiting_upload',
        processing_attempt: 0,
        processing_updated_at: new Date().toISOString(),
        error: null,
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<LectureProcessingState>>(
      `/lectures/${lectureId}/processing`,
    );
    return res.data;
  },

  async retryProcessing(lectureId: UUID): Promise<LectureUploadAcceptedData> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      const nextAttempt =
        (mockProcessingStore[lectureId]?.processing_attempt ?? 0) + 1;
      mockLecturesStore = mockLecturesStore.map((l) =>
        l.id === lectureId
          ? { ...l, processing_status: 'queued', updated_at: now }
          : l,
      );
      mockProcessingStore[lectureId] = {
        lecture_id: lectureId,
        processing_status: 'queued',
        processing_stage: 'queued',
        processing_attempt: nextAttempt,
        processing_updated_at: now,
        error: null,
      };
      return {
        lecture_id: lectureId,
        processing_status: 'queued',
        processing_stage: 'queued',
        processing_attempt: nextAttempt,
        status_url: `/api/v1/lectures/${lectureId}/processing`,
      };
    }

    const res = await apiClient.post<ApiSuccessResponse<LectureUploadAcceptedData>>(
      `/lectures/${lectureId}/processing/retry`,
      {},
    );
    return res.data;
  },

  async getTranscript(lectureId: UUID): Promise<LectureTranscript | null> {
    if (env.useMockData) {
      const transcript = MOCK_TRANSCRIPTS[lectureId];
      return transcript ? { ...transcript, segments: [...transcript.segments] } : null;
    }

    try {
      const res = await apiClient.get<ApiSuccessResponse<LectureTranscript>>(
        `/lectures/${lectureId}/transcript`,
      );
      return res.data;
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.code === 'not_found' || err.code === 'processing_not_complete')
      ) {
        return null;
      }
      throw err;
    }
  },
};
