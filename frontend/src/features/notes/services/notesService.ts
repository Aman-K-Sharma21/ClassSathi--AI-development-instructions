import { env } from '../../../config/env';
import { apiClient, ApiError } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import { MOCK_NOTES } from '../mocks/notes.mock';
import type {
  GenerateNotesAcceptedData,
  GenerateNotesPayload,
  LectureNote,
} from '../types';

/**
 * Typed Notes API service matching docs/api-contract.md Section 6.
 * Uses Teammate 1's shared apiClient exclusively.
 */

export const notesService = {
  async listByLecture(
    lectureId: UUID,
    params: PaginationParams = {},
  ): Promise<PaginatedData<LectureNote>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      const matching = MOCK_NOTES.filter((n) => n.lecture_id === lectureId);
      return {
        items: matching.slice(offset, offset + limit).map((n) => ({ ...n })),
        pagination: {
          limit,
          offset,
          total: matching.length,
        },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<LectureNote>>>(
      `/lectures/${lectureId}/notes`,
      { query: { limit: params.limit, offset: params.offset } },
    );
    return res.data;
  },

  async getById(noteId: UUID): Promise<LectureNote> {
    if (env.useMockData) {
      const found = MOCK_NOTES.find((n) => n.id === noteId);
      if (!found) {
        throw new ApiError(404, {
          code: 'not_found',
          message: 'Note not found in mock demo data.',
        });
      }
      return { ...found };
    }

    const res = await apiClient.get<ApiSuccessResponse<LectureNote>>(
      `/notes/${noteId}`,
    );
    return res.data;
  },

  async regenerate(
    lectureId: UUID,
    payload: GenerateNotesPayload = { include_definitions: true },
  ): Promise<GenerateNotesAcceptedData> {
    if (env.useMockData) {
      return {
        lecture_id: lectureId,
        status: 'queued',
        status_url: `/api/v1/lectures/${lectureId}/processing`,
      };
    }

    const res = await apiClient.post<ApiSuccessResponse<GenerateNotesAcceptedData>>(
      `/lectures/${lectureId}/notes/generate`,
      payload,
    );
    return res.data;
  },
};
