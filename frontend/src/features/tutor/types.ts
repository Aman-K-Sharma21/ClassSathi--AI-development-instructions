import type { ISODateTime, UUID } from '../../types/common';

/**
 * AI Tutor & chat types matching docs/api-contract.md Section 7.
 */
export interface ChatCitation {
  lecture_id: UUID;
  start_seconds: number;
  end_seconds: number;
}

export type ChatRole = 'user' | 'assistant';

export interface ChatMessageItem {
  id: UUID;
  role: ChatRole;
  content: string;
  citations?: ChatCitation[];
  created_at: ISODateTime;
}

export interface ChatSession {
  id: UUID;
  subject_id: UUID;
  title: string;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface CreateChatSessionPayload {
  subject_id: UUID;
  title: string;
}

export interface SendChatMessagePayload {
  content: string;
}

export interface SendChatMessageResponse {
  user_message: ChatMessageItem;
  assistant_message: ChatMessageItem;
  grounding: string;
}
