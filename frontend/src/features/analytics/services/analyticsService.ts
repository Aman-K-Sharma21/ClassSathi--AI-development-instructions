import { env } from '../../../config/env';
import { apiClient } from '../../../services/apiClient';
import type { ApiSuccessResponse, PaginatedData } from '../../../types/common';
import { MOCK_ANALYTICS_OVERVIEW, MOCK_TOPICS } from '../mocks/analytics.mock';
import type { AnalyticsOverview, TopicMasteryItem } from '../types';

/**
 * Typed Analytics service matching docs/api-contract.md Sections 10 & 11.
 */
export const analyticsService = {
  async getOverview(): Promise<AnalyticsOverview> {
    if (env.useMockData) {
      return {
        ...MOCK_ANALYTICS_OVERVIEW,
        period: { ...MOCK_ANALYTICS_OVERVIEW.period },
        ai_usage: { ...MOCK_ANALYTICS_OVERVIEW.ai_usage },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<AnalyticsOverview>>(
      '/analytics/overview',
    );
    return res.data;
  },

  async listTopics(weakOnly = false): Promise<PaginatedData<TopicMasteryItem>> {
    if (env.useMockData) {
      const items = weakOnly
        ? MOCK_TOPICS.filter((t) => Boolean(t.weak_reason))
        : MOCK_TOPICS;
      return {
        items: items.map((t) => ({ ...t })),
        pagination: { limit: 20, offset: 0, total: items.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<TopicMasteryItem>>>(
      '/learning/topics',
      { query: { weak_only: weakOnly, limit: 20, offset: 0 } },
    );
    return res.data;
  },
};
