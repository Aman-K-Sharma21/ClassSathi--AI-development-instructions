import { apiClient } from '@/services/apiClient';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  CreateTutorConversationInput,
  TutorConversation,
  TutorConversationListData,
  TutorMessageExchange,
  TutorMessageListData,
} from '../types';

export async function createTutorConversation(
  lectureId: string,
  input: CreateTutorConversationInput = {},
  signal?: AbortSignal,
): Promise<TutorConversation> {
  const body =
    typeof input.title === 'string' ? { title: input.title } : undefined;
  const response = await apiClient.post<ApiSuccessResponse<TutorConversation>>(
    `/lectures/${encodeURIComponent(lectureId)}/tutor/conversations`,
    body,
    { signal },
  );
  return response.data;
}

export async function listTutorConversations(
  params: {
    lectureId?: string;
    limit?: number;
    offset?: number;
  } = {},
  signal?: AbortSignal,
): Promise<TutorConversationListData> {
  const query: Record<string, string | number> = {};
  if (params.lectureId) query.lecture_id = params.lectureId;
  if (params.limit) query.limit = params.limit;
  if (params.offset) query.offset = params.offset;

  const response = await apiClient.get<ApiSuccessResponse<TutorConversationListData>>(
    '/tutor/conversations',
    { query, signal },
  );
  return response.data;
}

export async function getTutorConversation(
  conversationId: string,
  signal?: AbortSignal,
): Promise<TutorConversation> {
  const response = await apiClient.get<ApiSuccessResponse<TutorConversation>>(
    `/tutor/conversations/${encodeURIComponent(conversationId)}`,
    { signal },
  );
  return response.data;
}

export async function listTutorMessages(
  conversationId: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
): Promise<TutorMessageListData> {
  const query: Record<string, number> = {};
  if (params.limit) query.limit = params.limit;
  if (params.offset) query.offset = params.offset;

  const response = await apiClient.get<ApiSuccessResponse<TutorMessageListData>>(
    `/tutor/conversations/${encodeURIComponent(conversationId)}/messages`,
    { query, signal },
  );
  return response.data;
}

export async function submitTutorMessage(
  conversationId: string,
  question: string,
  signal?: AbortSignal,
): Promise<TutorMessageExchange> {
  const response = await apiClient.post<ApiSuccessResponse<TutorMessageExchange>>(
    `/tutor/conversations/${encodeURIComponent(conversationId)}/messages`,
    { question },
    { signal },
  );
  return response.data;
}