import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { isApiError } from '@/lib/errors';
import type {
  TutorConversation,
  TutorConversationListData,
  TutorConversationListParams,
  TutorMessageExchange,
  TutorMessageListData,
  TutorMessageListParams,
} from '../types';
import {
  createTutorConversation,
  getTutorConversation,
  listTutorConversations,
  listTutorMessages,
  submitTutorMessage,
} from '../services/tutorService';

export const tutorKeys = {
  all: ['tutor'] as const,
  conversations: () => [...tutorKeys.all, 'conversations'] as const,
  conversationList: (params: Record<string, unknown>) =>
    [...tutorKeys.conversations(), 'list', params] as const,
  conversationDetail: (id: string) =>
    [...tutorKeys.conversations(), 'detail', id] as const,
  messages: (conversationId: string, params: Record<string, unknown>) =>
    [...tutorKeys.all, 'messages', conversationId, params] as const,
};

export function useTutorConversationsQuery(params: TutorConversationListParams) {
  const { lectureId, limit, offset } = params;
  const rest = { lectureId, limit, offset };
  return useQuery<TutorConversationListData>({
    queryKey: tutorKeys.conversationList(rest as Record<string, unknown>),
    queryFn: ({ signal }) =>
      listTutorConversations(
        { lectureId, limit, offset },
        signal,
      ),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

export function useTutorConversationQuery(conversationId: string, enabled = true) {
  return useQuery<TutorConversation>({
    queryKey: tutorKeys.conversationDetail(conversationId),
    queryFn: ({ signal }) => getTutorConversation(conversationId, signal),
    enabled: Boolean(conversationId) && enabled,
    staleTime: 60_000,
  });
}

export function useTutorMessagesQuery(
  conversationId: string,
  params: TutorMessageListParams,
  enabled = true,
) {
  const { limit, offset } = params;
  return useQuery<TutorMessageListData>({
    queryKey: tutorKeys.messages(conversationId, { limit, offset }),
    queryFn: ({ signal }) =>
      listTutorMessages(conversationId, { limit, offset }, signal),
    enabled: Boolean(conversationId) && enabled,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
}

export function useCreateTutorConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      lectureId,
      title,
    }: {
      lectureId: string;
      title?: string | null;
    }) => createTutorConversation(lectureId, { title }),
    retry: 0,
    onSuccess: (conversation) => {
      queryClient.setQueryData(
        tutorKeys.conversationDetail(conversation.id),
        conversation,
      );
      void queryClient.invalidateQueries({ queryKey: tutorKeys.conversations() });
    },
  });
}

export function useSubmitTutorMessageMutation() {
  const queryClient = useQueryClient();
  return useMutation<TutorMessageExchange, unknown, {
    conversationId: string;
    question: string;
  }>({
    mutationFn: ({ conversationId, question }) =>
      submitTutorMessage(conversationId, question),
    retry: 0,
    onSuccess: (_exchange, { conversationId }) => {
      void queryClient.invalidateQueries({
        queryKey: tutorKeys.messages(conversationId, { limit: 20, offset: 0 }),
      });
      void queryClient.invalidateQueries({
        queryKey: tutorKeys.conversationDetail(conversationId),
      });
      void queryClient.invalidateQueries({ queryKey: tutorKeys.conversations() });
    },
  });
}

export function isTutorApiError(error: unknown): boolean {
  return isApiError(error);
}