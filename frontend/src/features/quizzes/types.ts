import type { ISODateTime, UUID } from '../../types/common';

/**
 * Quiz & attempt types matching docs/api-contract.md Section 8.
 * Note: correct_answer is NEVER included in quiz delivery responses.
 */
export interface QuizQuestion {
  id: UUID;
  position: number;
  question_type: 'multiple_choice';
  prompt: string;
  options: string[];
  explanation: string | null;
}

export interface QuizSummary {
  id: UUID;
  lecture_id: UUID;
  title: string;
  question_count: number;
  created_at: ISODateTime;
}

export interface QuizDetail {
  id: UUID;
  title: string;
  questions: QuizQuestion[];
}

export interface GenerateQuizPayload {
  title: string;
  question_count: number;
  difficulty: 'easy' | 'medium' | 'hard' | 'mixed';
  question_types?: ['multiple_choice'];
}

export interface QuizAttemptStart {
  id: UUID;
  quiz_id: UUID;
  status: 'in_progress' | 'submitted';
  started_at: ISODateTime;
  question_count: number;
}

export interface QuizSubmittedAnswerInput {
  question_id: UUID;
  answer: string;
}

export interface QuizAnswerResult {
  question_id: UUID;
  answer: string;
  is_correct: boolean;
  points_awarded: number;
}

export interface QuizAttemptResult {
  id: UUID;
  quiz_id: UUID;
  status: 'in_progress' | 'submitted';
  score: number;
  correct_count: number;
  question_count: number;
  answers?: QuizAnswerResult[];
  started_at?: ISODateTime;
  submitted_at?: ISODateTime;
}
