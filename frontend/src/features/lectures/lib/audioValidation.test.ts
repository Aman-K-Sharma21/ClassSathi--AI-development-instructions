import { describe, expect, it } from 'vitest';
import { ApiError } from '@/lib/errors';
import {
  AUDIO_LANGUAGE_OPTIONS,
  MAX_AUDIO_UPLOAD_BYTES,
  buildAudioUploadFormData,
  getAudioFileFormat,
  getAudioLanguageLabel,
  getAudioUploadError,
  normalizeAudioLanguageSelection,
  validateAudioFile,
  validateSelectedAudioFiles,
} from './audioValidation';

function audioFile(
  name: string,
  type = '',
  content: BlobPart = 'audio',
): File {
  return new File([content], name, { type });
}

function fileWithSize(name: string, size: number, type = 'audio/mpeg'): File {
  const file = audioFile(name, type);
  Object.defineProperty(file, 'size', { value: size });
  return file;
}

describe('audio file validation', () => {
  it.each([
    ['lecture.mp3', 'audio/mpeg', 'MP3'],
    ['lecture.wav', 'audio/wav', 'WAV'],
    ['lecture.wav', 'audio/x-wav', 'WAV'],
    ['lecture.m4a', 'audio/mp4', 'M4A'],
    ['lecture.m4a', 'audio/x-m4a', 'M4A'],
    ['lecture.webm', 'audio/webm', 'WebM'],
    ['LECTURE.MP3', 'audio/mpeg', 'MP3'],
  ])('accepts supported extension %s with MIME %s', (name, type, label) => {
    const file = audioFile(name, type);

    expect(getAudioFileFormat(name)?.shortLabel).toBe(label);
    expect(validateAudioFile(file)).toBeNull();
  });

  it('accepts a supported extension when the browser omits the MIME type', () => {
    expect(validateAudioFile(audioFile('lecture.mp3', ''))).toBeNull();
  });

  it('rejects unsupported and missing extensions', () => {
    expect(validateAudioFile(audioFile('notes.txt', 'text/plain'))).toMatch(
      /Unsupported file type/,
    );
    expect(validateAudioFile(audioFile('recording', 'audio/mpeg'))).toMatch(
      /Unsupported file type/,
    );
    expect(getAudioFileFormat('folder.mp3/recording')).toBeNull();
  });

  it('rejects an incompatible MIME type for a supported extension', () => {
    expect(
      validateAudioFile(audioFile('lecture.mp3', 'text/plain')),
    ).toMatch(/does not match the \.mp3 extension/);
    expect(
      validateAudioFile(audioFile('lecture.mp3', 'audio/wav')),
    ).toMatch(/does not match the \.mp3 extension/);
    expect(
      validateAudioFile(audioFile('lecture.webm', 'video/webm')),
    ).toMatch(/does not match the \.webm extension/);
  });

  it('ignores MIME parameters and case when comparing types', () => {
    expect(
      validateAudioFile(audioFile('lecture.mp3', 'Audio/MPEG; charset=binary')),
    ).toBeNull();
  });

  it('rejects empty files and files above the backend size limit', () => {
    expect(validateAudioFile(fileWithSize('empty.mp3', 0))).toMatch(
      /empty/,
    );
    expect(
      validateAudioFile(fileWithSize('exact.mp3', MAX_AUDIO_UPLOAD_BYTES)),
    ).toBeNull();
    expect(
      validateAudioFile(fileWithSize('large.mp3', MAX_AUDIO_UPLOAD_BYTES + 1)),
    ).toMatch(/larger than the 100 MB upload limit/);
  });

  it('selects exactly one file and reports multiple-file selection', () => {
    const file = audioFile('lecture.mp3', 'audio/mpeg');

    expect(validateSelectedAudioFiles([])).toEqual({ file: null, error: null });
    expect(validateSelectedAudioFiles([file])).toEqual({
      file,
      error: null,
    });
    expect(
      validateSelectedAudioFiles([file, audioFile('second.wav', 'audio/wav')]),
    ).toEqual({
      file: null,
      error: 'Choose one audio file at a time.',
    });
  });
});

describe('audio language selection and FormData', () => {
  it('offers automatic detection, English, Hindi and Assamese', () => {
    expect(AUDIO_LANGUAGE_OPTIONS.map((option) => option.label)).toEqual([
      'Automatic detection',
      'English',
      'Hindi',
      'Assamese',
    ]);
    expect(
      AUDIO_LANGUAGE_OPTIONS.find((option) => option.label === 'Assamese')
        ?.value,
    ).toBe('as');
    expect(getAudioLanguageLabel('as')).toBe('Assamese');
    expect(getAudioLanguageLabel('hi')).toBe('Hindi');
    expect(getAudioLanguageLabel('en')).toBe('English');
    expect(getAudioLanguageLabel('')).toBe('Automatic detection');
  });

  it('normalizes only backend-supported language codes', () => {
    expect(normalizeAudioLanguageSelection('en')).toBe('en');
    expect(normalizeAudioLanguageSelection('hi')).toBe('hi');
    expect(normalizeAudioLanguageSelection('as')).toBe('as');
    expect(normalizeAudioLanguageSelection('')).toBe('');
    expect(normalizeAudioLanguageSelection('fr')).toBe('');
  });

  it('builds multipart FormData with file and explicit language', () => {
    const file = audioFile('lecture.mp3', 'audio/mpeg');
    const formData = buildAudioUploadFormData({
      file,
      language: 'as',
    });

    expect(formData.get('file')).toBe(file);
    expect(formData.get('language')).toBe('as');
    expect(Array.from(formData.keys()).sort()).toEqual(['file', 'language']);
  });

  it('omits the language field for automatic detection', () => {
    const file = audioFile('lecture.mp3', 'audio/mpeg');
    const formData = buildAudioUploadFormData({
      file,
      language: null,
    });

    expect(formData.get('file')).toBe(file);
    expect(formData.has('language')).toBe(false);
    expect(Array.from(formData.keys())).toEqual(['file']);
  });
});

describe('audio upload error mapping', () => {
  it.each([
    ['payload_too_large', /100 MB upload limit/],
    ['audio_duration_limit_exceeded', /allowed duration/],
    ['unsupported_media_type', /format is not supported/],
    ['extension_content_type_mismatch', /extension and audio type do not match/],
    ['validation_error', /could not accept this audio file/],
    ['processing_in_progress', /already being processed/],
    ['not_found', /not found or is no longer available/],
    ['storage_unavailable', /storage is temporarily unavailable/i],
    ['authentication_required', /session could not be verified/],
    ['invalid_token', /session could not be verified/],
    ['auth_unavailable', /could not verify your session/],
    ['network_error', /connection was interrupted/],
    ['internal_error', /server could not finish the upload/],
  ])('maps backend error code %s to a clear message', (code, pattern) => {
    const error = new ApiError({
      status: code === 'network_error' ? 0 : 422,
      code,
      message: 'raw backend message',
      requestId: 'req_123',
    });

    const result = getAudioUploadError(error);

    expect(result.message).toMatch(pattern);
    expect(result.message).not.toBe('raw backend message');
    expect(result.requestId).toBe('req_123');
  });

  it('handles unknown API and non-API errors', () => {
    expect(
      getAudioUploadError(
        new ApiError({
          status: 500,
          code: 'unknown_code',
          message: 'Raw fallback.',
        }),
      ),
    ).toEqual({ message: 'Raw fallback.', requestId: null });
    expect(getAudioUploadError(new Error('Unexpected failure.'))).toEqual({
      message: 'Unexpected failure.',
      requestId: null,
    });
    expect(getAudioUploadError(null).message).toMatch(/upload failed/);
  });
});
