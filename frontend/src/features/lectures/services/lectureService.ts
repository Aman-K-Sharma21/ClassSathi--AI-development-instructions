import { apiClient } from '@/services/apiClient';
import type { ApiSuccessResponse } from '@/types/api';
import type {
  CreateLectureInput,
  Lecture,
  LectureListData,
  LectureListParams,
  UpdateLectureInput,
} from '../types';

function subjectLecturesPath(subjectId: string): string {
  return `/subjects/${encodeURIComponent(subjectId)}/lectures`;
}

function lecturePath(lectureId: string): string {
  return `/lectures/${encodeURIComponent(lectureId)}`;
}

export async function listLectures(
  subjectId: string,
  params: LectureListParams,
  signal?: AbortSignal,
): Promise<LectureListData> {
  const response = await apiClient.get<ApiSuccessResponse<LectureListData>>(
    subjectLecturesPath(subjectId),
    {
      query: { limit: params.limit, offset: params.offset },
      signal,
    },
  );

  return response.data;
}

export async function getLecture(
  lectureId: string,
  signal?: AbortSignal,
): Promise<Lecture> {
  const response = await apiClient.get<ApiSuccessResponse<Lecture>>(
    lecturePath(lectureId),
    { signal },
  );

  return response.data;
}

export async function createLecture(
  subjectId: string,
  input: CreateLectureInput,
): Promise<Lecture> {
  const response = await apiClient.post<ApiSuccessResponse<Lecture>>(
    subjectLecturesPath(subjectId),
    input,
  );

  return response.data;
}

export async function updateLecture(
  lectureId: string,
  changes: UpdateLectureInput,
): Promise<Lecture> {
  const response = await apiClient.patch<ApiSuccessResponse<Lecture>>(
    lecturePath(lectureId),
    changes,
  );

  return response.data;
}

export async function deleteLecture(lectureId: string): Promise<void> {
  await apiClient.delete<void>(lecturePath(lectureId));
}
