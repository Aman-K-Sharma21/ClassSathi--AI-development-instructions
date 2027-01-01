import { apiClient } from '@/services/apiClient';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  CreateSubjectInput,
  Subject,
  SubjectListData,
  SubjectListParams,
  UpdateSubjectInput,
} from '../types';

function subjectPath(subjectId: string): string {
  return `/subjects/${encodeURIComponent(subjectId)}`;
}

export async function listSubjects(
  params: SubjectListParams,
  signal?: AbortSignal,
): Promise<SubjectListData> {
  const response = await apiClient.get<ApiSuccessResponse<SubjectListData>>(
    '/subjects',
    {
      query: { limit: params.limit, offset: params.offset },
      signal,
    },
  );

  return response.data;
}

export async function getSubject(
  subjectId: string,
  signal?: AbortSignal,
): Promise<Subject> {
  const response = await apiClient.get<ApiSuccessResponse<Subject>>(
    subjectPath(subjectId),
    { signal },
  );

  return response.data;
}

export async function createSubject(
  input: CreateSubjectInput,
): Promise<Subject> {
  const response = await apiClient.post<ApiSuccessResponse<Subject>>(
    '/subjects',
    input,
  );

  return response.data;
}

export async function updateSubject(
  subjectId: string,
  changes: UpdateSubjectInput,
): Promise<Subject> {
  const response = await apiClient.patch<ApiSuccessResponse<Subject>>(
    subjectPath(subjectId),
    changes,
  );

  return response.data;
}

export async function deleteSubject(subjectId: string): Promise<void> {
  await apiClient.delete<void>(subjectPath(subjectId));
}
