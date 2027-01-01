import {
  useQuery,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import type { AnalyticsOverviewParams } from '../types';
import * as analyticsService from '../services/analyticsService';

export const analyticsKeys = {
  all: ['analytics'] as const,
  overview: (params: { periodDays: number; subjectId?: string }) =>
    [...analyticsKeys.all, 'overview', params] as const,
};

export function useAnalyticsOverviewQuery(params: AnalyticsOverviewParams) {
  const normalized = {
    periodDays: params.periodDays,
    subjectId: params.subjectId,
  };

  return useQuery({
    queryKey: analyticsKeys.overview(normalized),
    queryFn: ({ signal }) => analyticsService.getLearningAnalytics(params, signal),
    staleTime: 60_000,
    retry: (failureCount, error) => {
      if (failureCount >= 1) return false;
      if (isApiError(error)) {
        return error.status === 0 || error.status >= 500;
      }
      return false;
    },
    retryDelay: 300,
  });
}