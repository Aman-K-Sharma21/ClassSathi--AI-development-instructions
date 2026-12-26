import type { ISODateTime, UUID } from '../../types/common';

/**
 * Subject entity matching docs/api-contract.md Section 4.
 */
export interface Subject {
  id: UUID;
  name: string;
  description: string | null;
  color: string | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface CreateSubjectPayload {
  name: string;
  description?: string | null;
  color?: string | null;
}

export interface UpdateSubjectPayload {
  name?: string;
  description?: string | null;
  color?: string | null;
}
