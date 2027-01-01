import { apiClient, type UploadOptions } from '@/services/apiClient';
import type { ApiSuccessResponse } from '@/types/api';
import { buildAudioUploadFormData } from '../lib/audioValidation';
import type {
  LectureAudioUploadResult,
  UploadLectureAudioInput,
} from '../types';

function lectureAudioPath(lectureId: string): string {
  return `/lectures/${encodeURIComponent(lectureId)}/audio`;
}

export async function uploadLectureAudio(
  lectureId: string,
  input: UploadLectureAudioInput,
  options: UploadOptions = {},
): Promise<LectureAudioUploadResult> {
  const response = await apiClient.upload<
    ApiSuccessResponse<LectureAudioUploadResult>
  >(lectureAudioPath(lectureId), buildAudioUploadFormData(input), options);

  return response.data;
}
