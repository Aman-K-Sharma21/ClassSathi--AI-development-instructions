import { env } from '../../../config/env';
import { apiClient, ApiError } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import { MOCK_REVISION_PLANS } from '../mocks/revision.mock';
import type {
  RevisionPlanDetail,
  RevisionPlanSummary,
  RevisionTaskItem,
  UpdateRevisionTaskPayload,
} from '../types';

/**
 * Typed Revision Planner service matching docs/api-contract.md Section 10.
 * Does not invent scheduling rules or timezone conversions.
 */

const mockPlansStore: RevisionPlanDetail[] = MOCK_REVISION_PLANS.map((p) => ({
  ...p,
  tasks: p.tasks.map((t) => ({ ...t })),
}));

export const revisionService = {
  async listPlans(
    params: PaginationParams & { status?: string; subject_id?: UUID } = {},
  ): Promise<PaginatedData<RevisionPlanSummary>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      const items = mockPlansStore.map(({ tasks: _tasks, ...summary }) => summary);
      return {
        items: items.slice(offset, offset + limit),
        pagination: { limit, offset, total: items.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<RevisionPlanSummary>>>(
      '/revision-plans',
      {
        query: {
          limit: params.limit,
          offset: params.offset,
          status: params.status,
          subject_id: params.subject_id,
        },
      },
    );
    return res.data;
  },

  async getPlan(planId: UUID): Promise<RevisionPlanDetail> {
    if (env.useMockData) {
      const found = mockPlansStore.find((p) => p.id === planId);
      if (!found) {
        throw new ApiError(404, {
          code: 'not_found',
          message: 'Revision plan not found in mock demo data.',
        });
      }
      return { ...found, tasks: found.tasks.map((t) => ({ ...t })) };
    }

    const res = await apiClient.get<ApiSuccessResponse<RevisionPlanDetail>>(
      `/revision-plans/${planId}`,
    );
    return res.data;
  },

  async updateTask(
    taskId: UUID,
    payload: UpdateRevisionTaskPayload,
  ): Promise<RevisionTaskItem> {
    if (env.useMockData) {
      for (const plan of mockPlansStore) {
        const idx = plan.tasks.findIndex((t) => t.id === taskId);
        if (idx !== -1) {
          const existing = plan.tasks[idx];
          const nextStatus = payload.status ?? existing.status;
          const updated: RevisionTaskItem = {
            ...existing,
            status: nextStatus,
            scheduled_for: payload.scheduled_for ?? existing.scheduled_for,
            completed_at:
              nextStatus === 'completed' ? new Date().toISOString() : null,
          };
          plan.tasks[idx] = updated;
          return { ...updated };
        }
      }
      throw new ApiError(404, {
        code: 'not_found',
        message: 'Revision task not found in mock demo data.',
      });
    }

    const res = await apiClient.patch<ApiSuccessResponse<RevisionTaskItem>>(
      `/revision-tasks/${taskId}`,
      payload,
    );
    return res.data;
  },
};
