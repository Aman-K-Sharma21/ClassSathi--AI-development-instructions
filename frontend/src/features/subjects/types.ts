import type { ISODateTime, PaginationMeta, UUID } from '@/types/api';

export interface Subject {
  id: UUID;
  name: string;
  description: string | null;
  color: string | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface SubjectListParams {
  limit: number;
  offset: number;
}

export interface SubjectListData {
  items: Subject[];
  pagination: PaginationMeta;
}

export interface CreateSubjectInput {
  name: string;
  description?: string | null;
  color?: string | null;
}

export interface UpdateSubjectInput {
  name?: string;
  description?: string | null;
  color?: string | null;
}
