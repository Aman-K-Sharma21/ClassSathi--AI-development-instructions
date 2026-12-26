import type { ISODate, ISODateTime, UUID } from '../../types/common';

/**
 * Revision plan & task types matching docs/api-contract.md Section 10.
 */
export type RevisionTaskStatus = 'pending' | 'completed' | 'skipped';

export interface RevisionTaskItem {
  id: UUID;
  revision_plan_id?: UUID;
  title: string;
  task_type: string;
  scheduled_for: ISODate;
  status: RevisionTaskStatus;
  lecture_id?: UUID | null;
  completed_at?: ISODateTime | null;
}

export interface RevisionPlanSummary {
  id: UUID;
  subject_id: UUID | null;
  title: string;
  start_date: ISODate;
  end_date: ISODate;
  target_date: ISODate | null;
  status: string;
  created_at?: ISODateTime;
}

export interface RevisionPlanDetail extends RevisionPlanSummary {
  tasks: RevisionTaskItem[];
}

export interface UpdateRevisionTaskPayload {
  status?: RevisionTaskStatus;
  scheduled_for?: ISODate;
}
