import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export type RevisionPlanStatus = 'active' | 'completed' | 'archived';
export type RevisionTaskStatus = 'pending' | 'completed' | 'skipped';
export type RevisionTaskPriority = 'high' | 'normal';

export interface RevisionTask {
  id: UUID;
  title: string;
  task_type: string;
  priority: RevisionTaskPriority;
  description: string;
  scheduled_for: string;
  status: RevisionTaskStatus;
  position: number;
  completed_at: ISODateTime | null;
  lecture_id: UUID | null;
  lecture_title: string | null;
  topic_key: string | null;
}

export interface RevisionPlanSummary {
  id: UUID;
  subject_id: UUID | null;
  title: string;
  start_date: string;
  end_date: string;
  target_date: string | null;
  status: RevisionPlanStatus;
  total_tasks: number;
  pending_tasks: number;
  completed_tasks: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface RevisionPlanDetail extends RevisionPlanSummary {
  tasks: RevisionTask[];
}

export interface RevisionPlanGeneratedData extends RevisionPlanDetail {
  created_tasks: number;
}

export interface RevisionPlanListData {
  items: RevisionPlanSummary[];
  pagination: PaginationMeta;
}

export interface RevisionPlanListParams {
  status?: RevisionPlanStatus;
  subjectId?: string;
  subject_id?: string;
  limit: number;
  offset: number;
}

export interface GenerateRevisionPlanInput {
  subjectId?: string;
  lectureId?: string;
  horizonDays?: number;
  subject_id?: string;
  lecture_id?: string;
  horizon_days?: number;
}

export interface UpdateRevisionTaskStatusInput {
  status: RevisionTaskStatus;
}