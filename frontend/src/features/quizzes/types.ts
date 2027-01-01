import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export type QuizDifficulty = 'easy' | 'medium' | 'hard' | 'mixed';
export type QuizQuestionType = 'multiple_choice';
export type QuizAttemptStatus = 'in_progress' | 'submitted' | 'expired';

export interface QuizQuestion {
  id: UUID;
  position: number;
  question_type: QuizQuestionType;
  prompt: string;
  options: string[] | null;
}

export interface Quiz {
  id: UUID;
  title: string;
  questions: QuizQuestion[];
}

export interface QuizListItem {
  id: UUID;
  lecture_id: UUID | null;
  title: string;
  question_count: number;
  created_at: ISODateTime;
}

export interface QuizListParams {
  lecture_id?: string;
  limit: number;
  offset: number;
}

export interface QuizListData {
  items: QuizListItem[];
  pagination: PaginationMeta;
}

export interface QuizGenerateInput {
  title: string;
  question_count: number;
  difficulty: QuizDifficulty;
  question_types: QuizQuestionType[];
}

export interface QuizAttemptStart {
  id: UUID;
  quiz_id: UUID;
  status: QuizAttemptStatus;
  started_at: ISODateTime;
  question_count: number | null;
}

export interface QuizAttemptSummary {
  id: UUID;
  quiz_id: UUID;
  status: QuizAttemptStatus;
  score: number | null;
  correct_count: number | null;
  question_count: number | null;
  started_at: ISODateTime;
  submitted_at: ISODateTime | null;
}

export interface QuizAttemptAnswer {
  question_id: UUID;
  answer: string;
  is_correct: boolean | null;
  points_awarded: number | null;
  explanation: string | null;
}

export interface QuizAttempt extends QuizAttemptSummary {
  answers: QuizAttemptAnswer[];
}

export interface QuizAttemptListParams {
  limit: number;
  offset: number;
}

export interface QuizAttemptListData {
  items: QuizAttemptSummary[];
  pagination: PaginationMeta;
}

export interface QuizAnswerSubmission {
  question_id: UUID;
  answer: string;
}

export interface QuizAttemptSubmitInput {
  answers: QuizAnswerSubmission[];
}