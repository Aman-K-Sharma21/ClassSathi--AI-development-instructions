import { env } from '../../../config/env';
import { apiClient } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import { MOCK_SUBJECTS } from '../mocks/subjects.mock';
import type { CreateSubjectPayload, Subject, UpdateSubjectPayload } from '../types';

/**
 * Typed Subject API service matching docs/api-contract.md Section 4.
 * Uses Teammate 1's shared apiClient exclusively.
 */

let mockSubjectsStore: Subject[] = MOCK_SUBJECTS.map((s) => ({ ...s }));

function createMockId(): UUID {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mock-subj-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

export const subjectService = {
  async list(params: PaginationParams = {}): Promise<PaginatedData<Subject>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      return {
        items: mockSubjectsStore.slice(offset, offset + limit).map((s) => ({ ...s })),
        pagination: {
          limit,
          offset,
          total: mockSubjectsStore.length,
        },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<Subject>>>('/subjects', {
      query: { limit: params.limit, offset: params.offset },
    });
    return res.data;
  },

  async getById(subjectId: UUID): Promise<Subject> {
    if (env.useMockData) {
      const found = mockSubjectsStore.find((s) => s.id === subjectId);
      if (!found) {
        throw new Error('Subject not found in mock demo data.');
      }
      return { ...found };
    }

    const res = await apiClient.get<ApiSuccessResponse<Subject>>(`/subjects/${subjectId}`);
    return res.data;
  },

  async create(payload: CreateSubjectPayload): Promise<Subject> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      const created: Subject = {
        id: createMockId(),
        name: payload.name.trim(),
        description: payload.description?.trim() || null,
        color: payload.color?.trim() || null,
        created_at: now,
        updated_at: now,
      };
      mockSubjectsStore = [created, ...mockSubjectsStore];
      return { ...created };
    }

    const res = await apiClient.post<ApiSuccessResponse<Subject>>('/subjects', payload);
    return res.data;
  },

  async update(subjectId: UUID, payload: UpdateSubjectPayload): Promise<Subject> {
    if (env.useMockData) {
      const idx = mockSubjectsStore.findIndex((s) => s.id === subjectId);
      if (idx === -1) {
        throw new Error('Subject not found in mock demo data.');
      }
      const existing = mockSubjectsStore[idx];
      const updated: Subject = {
        ...existing,
        name: payload.name !== undefined ? payload.name.trim() : existing.name,
        description:
          payload.description !== undefined
            ? payload.description?.trim() || null
            : existing.description,
        color: payload.color !== undefined ? payload.color?.trim() || null : existing.color,
        updated_at: new Date().toISOString(),
      };
      mockSubjectsStore = [
        ...mockSubjectsStore.slice(0, idx),
        updated,
        ...mockSubjectsStore.slice(idx + 1),
      ];
      return { ...updated };
    }

    const res = await apiClient.patch<ApiSuccessResponse<Subject>>(
      `/subjects/${subjectId}`,
      payload,
    );
    return res.data;
  },

  async remove(subjectId: UUID): Promise<void> {
    if (env.useMockData) {
      mockSubjectsStore = mockSubjectsStore.filter((s) => s.id !== subjectId);
      return;
    }

    await apiClient.delete<void>(`/subjects/${subjectId}`);
  },
};
