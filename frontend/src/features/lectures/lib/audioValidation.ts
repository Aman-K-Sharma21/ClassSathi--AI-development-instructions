import { isApiError } from '@/lib/errors';
import type {
  LectureAudioLanguage,
  UploadLectureAudioInput,
} from '../types';

export const MAX_AUDIO_UPLOAD_BYTES = 100_000_000;
export const MAX_AUDIO_UPLOAD_LABEL = '100 MB';
export const AUDIO_PROCESSING_BLOCKED_MESSAGE =
  'Upload is unavailable while this lecture is being processed. Wait for processing to finish, then try again.';

export interface SupportedAudioFormat {
  extension: '.mp3' | '.wav' | '.m4a' | '.webm';
  label: string;
  shortLabel: string;
  mimeTypes: readonly string[];
}

export const SUPPORTED_AUDIO_FORMATS: readonly SupportedAudioFormat[] = [
  {
    extension: '.mp3',
    label: 'MP3 audio',
    shortLabel: 'MP3',
    mimeTypes: ['audio/mpeg'],
  },
  {
    extension: '.wav',
    label: 'WAV audio',
    shortLabel: 'WAV',
    mimeTypes: ['audio/wav', 'audio/x-wav'],
  },
  {
    extension: '.m4a',
    label: 'M4A audio',
    shortLabel: 'M4A',
    mimeTypes: ['audio/mp4', 'audio/x-m4a'],
  },
  {
    extension: '.webm',
    label: 'WebM audio',
    shortLabel: 'WebM',
    mimeTypes: ['audio/webm'],
  },
];

const FORMAT_BY_EXTENSION = new Map<string, SupportedAudioFormat>(
  SUPPORTED_AUDIO_FORMATS.map((format) => [format.extension, format]),
);

export const AUDIO_FILE_ACCEPT = [
  ...SUPPORTED_AUDIO_FORMATS.map((format) => format.extension),
  ...SUPPORTED_AUDIO_FORMATS.flatMap((format) => format.mimeTypes),
].join(',');

export type AudioLanguageSelection = '' | LectureAudioLanguage;

export interface AudioLanguageOption {
  value: AudioLanguageSelection;
  label: string;
}

export const AUDIO_LANGUAGE_OPTIONS: readonly AudioLanguageOption[] = [
  { value: '', label: 'Automatic detection' },
  { value: 'en', label: 'English' },
  { value: 'hi', label: 'Hindi' },
  { value: 'as', label: 'Assamese' },
];

export function getAudioFileExtension(filename: string): string {
  const normalized = filename.replace(/\\/g, '/');
  const baseName = normalized.slice(normalized.lastIndexOf('/') + 1);
  const dotIndex = baseName.lastIndexOf('.');

  if (dotIndex <= 0) {
    return '';
  }

  return baseName.slice(dotIndex).toLowerCase();
}

export function getAudioFileFormat(
  filename: string,
): SupportedAudioFormat | null {
  return FORMAT_BY_EXTENSION.get(getAudioFileExtension(filename)) ?? null;
}

export function validateAudioFile(file: File): string | null {
  const format = getAudioFileFormat(file.name);

  if (!format) {
    return 'Unsupported file type. Choose an MP3, WAV, M4A, or WebM audio file.';
  }

  if (file.size === 0) {
    return 'This file is empty. Choose a recording that contains audio.';
  }

  if (file.size > MAX_AUDIO_UPLOAD_BYTES) {
    return `This file is larger than the ${MAX_AUDIO_UPLOAD_LABEL} upload limit. Choose a smaller recording.`;
  }

  const suppliedType = file.type.split(';', 1)[0].trim().toLowerCase();

  if (suppliedType && !format.mimeTypes.includes(suppliedType)) {
    return `The file type does not match the ${format.extension} extension. Choose a valid ${format.shortLabel} file.`;
  }

  return null;
}

export interface AudioFileSelection {
  file: File | null;
  error: string | null;
}

export function validateSelectedAudioFiles(
  files: readonly File[],
): AudioFileSelection {
  const file = files[0];

  if (!file) {
    return { file: null, error: null };
  }

  if (files.length > 1) {
    return { file: null, error: 'Choose one audio file at a time.' };
  }

  const error = validateAudioFile(file);

  return error
    ? { file: null, error }
    : { file, error: null };
}

export function isLectureAudioLanguage(
  value: string,
): value is LectureAudioLanguage {
  return value === 'en' || value === 'hi' || value === 'as';
}

export function normalizeAudioLanguageSelection(
  value: string,
): AudioLanguageSelection {
  return isLectureAudioLanguage(value) ? value : '';
}

export function getAudioLanguageLabel(
  value: AudioLanguageSelection,
): string {
  return (
    AUDIO_LANGUAGE_OPTIONS.find((option) => option.value === value)
      ?.label ?? 'Automatic detection'
  );
}

/** Automatic detection omits the language field from the multipart body. */
export function buildAudioUploadFormData({
  file,
  language,
}: UploadLectureAudioInput): FormData {
  const formData = new FormData();
  formData.append('file', file);

  if (language) {
    formData.append('language', language);
  }

  return formData;
}

export function isUploadAbortError(error: unknown): boolean {
  const isDomAbort =
    typeof DOMException !== 'undefined' &&
    error instanceof DOMException &&
    error.name === 'AbortError';
  const isErrorAbort =
    error instanceof Error && error.name === 'AbortError';

  return isDomAbort || isErrorAbort;
}

export interface AudioUploadErrorMessage {
  message: string;
  requestId: string | null;
}

export function getAudioUploadError(
  error: unknown,
): AudioUploadErrorMessage {
  if (!isApiError(error)) {
    return {
      message:
        error instanceof Error && error.message
          ? error.message
          : 'The upload failed. Please try again.',
      requestId: null,
    };
  }

  const requestId = error.requestId;

  switch (error.code) {
    case 'payload_too_large':
      return {
        message: `This file is larger than the ${MAX_AUDIO_UPLOAD_LABEL} upload limit. Choose a smaller recording.`,
        requestId,
      };
    case 'audio_duration_limit_exceeded':
      return {
        message:
          "This recording is longer than the server's allowed duration. Choose a shorter recording.",
        requestId,
      };
    case 'unsupported_media_type':
      return {
        message:
          'This audio format is not supported. Choose an MP3, WAV, M4A, or WebM recording.',
        requestId,
      };
    case 'extension_content_type_mismatch':
      return {
        message:
          'The file extension and audio type do not match. Choose a file with the correct extension.',
        requestId,
      };
    case 'validation_error':
      return {
        message:
          'The server could not accept this audio file. It may be empty, damaged, or not valid audio. Try another recording.',
        requestId,
      };
    case 'processing_in_progress':
      return {
        message:
          'This lecture is already being processed. Wait for processing to finish before uploading another recording.',
        requestId,
      };
    case 'not_found':
      return {
        message: 'This lecture was not found or is no longer available.',
        requestId,
      };
    case 'storage_unavailable':
      return {
        message:
          'Audio storage is temporarily unavailable. Your file was not accepted. Please try again.',
        requestId,
      };
    case 'authentication_required':
    case 'invalid_token':
      return {
        message:
          'Your session could not be verified. Sign in again, then try the upload.',
        requestId,
      };
    case 'auth_unavailable':
      return {
        message:
          'ClassSathi could not verify your session right now. Your file was not accepted. Please try again.',
        requestId,
      };
    case 'network_error':
      return {
        message:
          'The upload connection was interrupted before the server confirmed the recording. Check your connection and the lecture status, then try again.',
        requestId,
      };
    case 'internal_error':
      return {
        message:
          'The server could not finish the upload. Please try again.',
        requestId,
      };
    default:
      return {
        message: error.message || 'The upload failed. Please try again.',
        requestId,
      };
  }
}
