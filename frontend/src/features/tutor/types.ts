import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export interface TutorSourceRef {
  passage_id?: string;
  source_type?: string;
  source_refs?: Array<{
    start_seconds?: number;
    end_seconds?: number;
  }>;
  start_seconds?: number | null;
  end_seconds?: number | null;
  segment_ids?: string[];
  note_id?: string | null;
  transcript_id?: string | null;
}

export interface TutorConversation {
  id: UUID;
  lecture_id: UUID;
  title: string | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface TutorConversationListData {
  items: TutorConversation[];
  pagination: PaginationMeta;
}

export interface TutorMessage {
  id: UUID;
  role: 'user' | 'assistant';
  content: string;
  source_refs: TutorSourceRef[];
  created_at: ISODateTime;
}

export interface TutorMessageListData {
  items: TutorMessage[];
  pagination: PaginationMeta;
}

export interface TutorMessageExchange {
  user_message: TutorMessage;
  assistant_message: TutorMessage;
  has_relevant_context: boolean;
}

export interface CreateTutorConversationInput {
  title?: string | null;
}

export interface TutorMessageSubmitInput {
  question: string;
}

export interface TutorConversationListParams {
  lectureId?: string;
  limit: number;
  offset: number;
}

export interface TutorMessageListParams {
  limit: number;
  offset: number;
}