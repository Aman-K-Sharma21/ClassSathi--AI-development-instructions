import { env } from '../../../config/env';
import { apiClient } from '../../../services/apiClient';
import type {
  ApiSuccessResponse,
  PaginatedData,
  PaginationParams,
  UUID,
} from '../../../types/common';
import { MOCK_TUTOR_MESSAGES, MOCK_TUTOR_SESSIONS } from '../mocks/tutor.mock';
import type {
  ChatMessageItem,
  ChatSession,
  CreateChatSessionPayload,
  SendChatMessagePayload,
  SendChatMessageResponse,
} from '../types';

/**
 * Typed AI Tutor service matching docs/api-contract.md Section 7.
 * Uses Teammate 1's shared apiClient exclusively.
 */

let mockSessionsStore: ChatSession[] = MOCK_TUTOR_SESSIONS.map((s) => ({ ...s }));
const mockMessagesStore: Record<string, ChatMessageItem[]> = Object.fromEntries(
  Object.entries(MOCK_TUTOR_MESSAGES).map(([k, v]) => [k, v.map((m) => ({ ...m }))]),
);

function makeId(prefix: string): UUID {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

export const tutorService = {
  async listSessions(params: PaginationParams = {}): Promise<PaginatedData<ChatSession>> {
    if (env.useMockData) {
      const limit = params.limit ?? 20;
      const offset = params.offset ?? 0;
      return {
        items: mockSessionsStore.slice(offset, offset + limit).map((s) => ({ ...s })),
        pagination: { limit, offset, total: mockSessionsStore.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<ChatSession>>>(
      '/chat/sessions',
      { query: { limit: params.limit, offset: params.offset } },
    );
    return res.data;
  },

  async createSession(payload: CreateChatSessionPayload): Promise<ChatSession> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      const created: ChatSession = {
        id: makeId('mock-chat'),
        subject_id: payload.subject_id,
        title: payload.title.trim(),
        created_at: now,
        updated_at: now,
      };
      mockSessionsStore = [created, ...mockSessionsStore];
      mockMessagesStore[created.id] = [];
      return { ...created };
    }

    const res = await apiClient.post<ApiSuccessResponse<ChatSession>>(
      '/chat/sessions',
      payload,
    );
    return res.data;
  },

  async deleteSession(sessionId: UUID): Promise<void> {
    if (env.useMockData) {
      mockSessionsStore = mockSessionsStore.filter((s) => s.id !== sessionId);
      delete mockMessagesStore[sessionId];
      return;
    }

    await apiClient.delete<void>(`/chat/sessions/${sessionId}`);
  },

  async listMessages(
    sessionId: UUID,
    params: PaginationParams = {},
  ): Promise<PaginatedData<ChatMessageItem>> {
    if (env.useMockData) {
      const limit = params.limit ?? 50;
      const offset = params.offset ?? 0;
      const all = mockMessagesStore[sessionId] ?? [];
      return {
        items: all.slice(offset, offset + limit).map((m) => ({ ...m })),
        pagination: { limit, offset, total: all.length },
      };
    }

    const res = await apiClient.get<ApiSuccessResponse<PaginatedData<ChatMessageItem>>>(
      `/chat/sessions/${sessionId}/messages`,
      { query: { limit: params.limit, offset: params.offset } },
    );
    return res.data;
  },

  async sendMessage(
    sessionId: UUID,
    payload: SendChatMessagePayload,
  ): Promise<SendChatMessageResponse> {
    if (env.useMockData) {
      const now = new Date().toISOString();
      const userMessage: ChatMessageItem = {
        id: makeId('mock-msg-u'),
        role: 'user',
        content: payload.content.trim(),
        created_at: now,
      };
      const assistantMessage: ChatMessageItem = {
        id: makeId('mock-msg-a'),
        role: 'assistant',
        content: `Demo mock reply for: "${payload.content.trim()}". Connect the FastAPI /api/v1/chat/sessions/{session_id}/messages endpoint for real grounded AI answers.`,
        citations: [
          {
            lecture_id: '627b3195-ec09-4c7a-8dcb-899422968b6d',
            start_seconds: 0.0,
            end_seconds: 12.0,
          },
        ],
        created_at: new Date(Date.now() + 250).toISOString(),
      };
      const existing = mockMessagesStore[sessionId] ?? [];
      mockMessagesStore[sessionId] = [...existing, userMessage, assistantMessage];
      mockSessionsStore = mockSessionsStore.map((s) =>
        s.id === sessionId ? { ...s, updated_at: now } : s,
      );
      return {
        user_message: userMessage,
        assistant_message: assistantMessage,
        grounding: 'mock_demo',
      };
    }

    const res = await apiClient.post<ApiSuccessResponse<SendChatMessageResponse>>(
      `/chat/sessions/${sessionId}/messages`,
      payload,
    );
    return res.data;
  },
};
