import {
  CheckCircle2,
  CircleAlert,
  Clock3,
  Loader2,
  Mic,
  Upload,
  X,
} from 'lucide-react';
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import type { UploadProgressEvent } from '@/services/apiClient';
import {
  formatDateTime,
  formatDuration,
  formatFileSize,
} from '@/lib/formatters';
import { useUploadLectureAudioMutation } from '../hooks/useAudioUpload';
import {
  AUDIO_LANGUAGE_OPTIONS,
  AUDIO_PROCESSING_BLOCKED_MESSAGE,
  getAudioUploadError,
  getAudioLanguageLabel,
  isUploadAbortError,
  normalizeAudioLanguageSelection,
  validateAudioFile,
  type AudioLanguageSelection,
} from '../lib/audioValidation';
import { isLectureProcessingActive } from '../lib/lectureValidation';
import type {
  Lecture,
  LectureAudioUploadResult,
} from '../types';
import { AudioDropzone } from './AudioDropzone';
import { ReplaceAudioDialog } from './ReplaceAudioDialog';

interface LectureAudioUploadProps {
  lecture: Lecture;
}

const UPLOAD_CANCELLED_MESSAGE =
  'Upload cancelled before the server confirmed the recording. Check the lecture status before you try again.';

export function LectureAudioUpload({ lecture }: LectureAudioUploadProps) {
  const uploadMutation = useUploadLectureAudioMutation();
  const abortRef = useRef<AbortController | null>(null);
  const uploadingRef = useRef(false);
  const mountedRef = useRef(true);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [language, setLanguage] = useState<AudioLanguageSelection>('');
  const [replaceDialogOpen, setReplaceDialogOpen] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [progress, setProgress] = useState<UploadProgressEvent | null>(null);
  const [acceptedUpload, setAcceptedUpload] =
    useState<LectureAudioUploadResult | null>(null);
  const [cancelled, setCancelled] = useState(false);

  const processingActive = isLectureProcessingActive(
    lecture.processing_status,
  );
  const hasExistingAudio =
    lecture.processing_status !== 'awaiting_upload';
  const uploadError = uploadMutation.error;
  const uploadErrorInfo =
    uploadError && !cancelled ? getAudioUploadError(uploadError) : null;
  const isProcessingConflict =
    uploadErrorInfo?.message === AUDIO_PROCESSING_BLOCKED_MESSAGE;

  useEffect(() => {
    mountedRef.current = true;

    return () => {
      mountedRef.current = false;
      abortRef.current?.abort();
    };
  }, []);

  function resetUploadFeedback() {
    uploadMutation.reset();
    setCancelled(false);
    setProgress(null);
  }

  function handleFilesSelected(files: File[]) {
    if (uploadingRef.current) {
      return;
    }

    const file = files[0];

    if (files.length > 1) {
      setFileError('Choose one audio file at a time.');
      return;
    }

    if (!file) {
      return;
    }

    const validationMessage = validateAudioFile(file);

    if (validationMessage) {
      setSelectedFile(null);
      setFileError(validationMessage);
      resetUploadFeedback();
      return;
    }

    setSelectedFile(file);
    setFileError(null);
    setAcceptedUpload(null);
    resetUploadFeedback();
  }

  function handleRemoveFile() {
    if (uploadingRef.current) {
      return;
    }

    setSelectedFile(null);
    setFileError(null);
    setAcceptedUpload(null);
    resetUploadFeedback();
  }

  function handleLanguageChange(value: string) {
    setLanguage(normalizeAudioLanguageSelection(value));
  }

  function beginUpload() {
    if (
      !selectedFile ||
      uploadingRef.current ||
      processingActive ||
      lecture.processing_status === 'awaiting_upload' &&
        acceptedUpload !== null
    ) {
      return;
    }

    const file = selectedFile;
    const controller = new AbortController();

    abortRef.current = controller;
    uploadingRef.current = true;
    setIsUploading(true);
    setCancelled(false);
    setAcceptedUpload(null);
    setProgress({ loaded: 0, total: file.size, percent: 0 });
    uploadMutation.reset();

    uploadMutation.mutate(
      {
        lectureId: lecture.id,
        subjectId: lecture.subject_id,
        file,
        language: language || null,
        signal: controller.signal,
        onProgress: (nextProgress) => {
          if (mountedRef.current) {
            setProgress(nextProgress);
          }
        },
      },
      {
        onSuccess: (result) => {
          abortRef.current = null;
          uploadingRef.current = false;
          if (!mountedRef.current) {
            return;
          }
          setIsUploading(false);
          setProgress(null);
          setAcceptedUpload(result);
          setSelectedFile(null);
          setFileError(null);
        },
        onError: (error) => {
          abortRef.current = null;
          uploadingRef.current = false;
          if (!mountedRef.current) {
            return;
          }
          setIsUploading(false);
          setProgress(null);
          if (isUploadAbortError(error)) {
            setCancelled(true);
          }
        },
      },
    );
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (uploadingRef.current || processingActive) {
      return;
    }

    if (!selectedFile) {
      setFileError('Choose an audio file before uploading.');
      return;
    }

    const validationMessage = validateAudioFile(selectedFile);

    if (validationMessage) {
      setFileError(validationMessage);
      return;
    }

    if (hasExistingAudio) {
      setReplaceDialogOpen(true);
      return;
    }

    beginUpload();
  }

  function handleCancelUpload() {
    abortRef.current?.abort();
  }

  const uploadDisabled =
    isUploading || processingActive || !selectedFile;
  const processedStatusLabel = acceptedUpload
    ? acceptedUpload.processing_status === 'queued'
      ? 'Queued'
      : acceptedUpload.processing_status
    : '';

  return (
    <section
      aria-labelledby="lecture-audio-heading"
      className="overflow-hidden rounded-2xl border border-border/80 bg-card shadow-card"
    >
      <div className="border-b border-border/70 p-5 sm:p-6">
        <div className="flex items-start gap-3.5">
          <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/15">
            <Mic className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <h2
              id="lecture-audio-heading"
              className="text-lg font-semibold tracking-[-0.015em] text-foreground"
            >
              Lecture audio
            </h2>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">
              Upload the classroom recording for this lecture. The server
              checks the audio file before it enters the processing queue.
            </p>
          </div>
        </div>
      </div>

      <div className="space-y-5 p-5 sm:p-6">
        {acceptedUpload ? (
          <div
            role="status"
            aria-labelledby="audio-upload-accepted-heading"
            className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 p-4 sm:p-5 dark:border-emerald-400/25"
          >
            <div className="flex items-start gap-3">
              <CheckCircle2
                className="mt-0.5 size-5 shrink-0 text-emerald-700 dark:text-emerald-300"
                aria-hidden="true"
              />
              <div className="min-w-0 space-y-3">
                <div>
                  <h3
                    id="audio-upload-accepted-heading"
                    className="text-sm font-semibold text-emerald-900 dark:text-emerald-200"
                  >
                    Recording accepted
                  </h3>
                  <p className="mt-1 text-sm leading-6 text-emerald-900/80 dark:text-emerald-100/80">
                    The server received the recording and queued it for
                    processing. Transcription and notes are not ready yet.
                  </p>
                </div>

                <dl className="grid gap-x-6 gap-y-2 text-xs sm:grid-cols-2">
                  <div className="min-w-0">
                    <dt className="text-emerald-900/70 dark:text-emerald-100/70">
                      File
                    </dt>
                    <dd className="break-all font-medium text-emerald-950 dark:text-emerald-50">
                      {acceptedUpload.audio.display_name}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-emerald-900/70 dark:text-emerald-100/70">
                      Processing state
                    </dt>
                    <dd className="font-medium text-emerald-950 dark:text-emerald-50">
                      {processedStatusLabel}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-emerald-900/70 dark:text-emerald-100/70">
                      Size
                    </dt>
                    <dd className="font-medium text-emerald-950 dark:text-emerald-50">
                      {formatFileSize(acceptedUpload.audio.size_bytes)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-emerald-900/70 dark:text-emerald-100/70">
                      Uploaded
                    </dt>
                    <dd className="font-medium text-emerald-950 dark:text-emerald-50">
                      {formatDateTime(acceptedUpload.audio.uploaded_at)}
                    </dd>
                  </div>
                  {acceptedUpload.audio.duration_seconds !== null ? (
                    <div>
                      <dt className="text-emerald-900/70 dark:text-emerald-100/70">
                        Duration
                      </dt>
                      <dd className="font-medium text-emerald-950 dark:text-emerald-50">
                        {formatDuration(
                          acceptedUpload.audio.duration_seconds,
                        )}
                      </dd>
                    </div>
                  ) : null}
                </dl>
              </div>
            </div>
          </div>
        ) : null}

        {processingActive ? (
          <FormAlert tone="warning">
            <span className="font-medium">{AUDIO_PROCESSING_BLOCKED_MESSAGE}</span>
            <span className="mt-1 block text-xs leading-5">
              Current processing state:{' '}
              {lecture.processing_status.replace(/_/g, ' ')}.
            </span>
          </FormAlert>
        ) : null}

        {!processingActive ? (
          <form onSubmit={handleSubmit} noValidate className="space-y-5">
            {!acceptedUpload ? (
              <>
                {hasExistingAudio ? (
                  <FormAlert tone="info">
                    This lecture already has a stored recording. A new upload
                    replaces it after you confirm.
                  </FormAlert>
                ) : null}

                <AudioDropzone
                  selectedFile={selectedFile}
                  disabled={isUploading}
                  onFilesSelected={handleFilesSelected}
                  onRemove={handleRemoveFile}
                />

                {fileError ? (
                  <p
                    role="alert"
                    className="flex items-start gap-2 text-xs font-medium leading-5 text-destructive"
                  >
                    <CircleAlert
                      className="mt-0.5 size-4 shrink-0"
                      aria-hidden="true"
                    />
                    {fileError}
                  </p>
                ) : null}

                <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
                  <div className="space-y-2">
                    <Label htmlFor="lecture-audio-language">
                      Spoken language
                    </Label>
                    <select
                      id="lecture-audio-language"
                      name="language"
                      value={language}
                      onChange={(event) =>
                        handleLanguageChange(event.target.value)
                      }
                      disabled={isUploading}
                      aria-describedby="lecture-audio-language-hint"
                      className="flex h-10 w-full rounded-lg border border-input bg-background px-3 text-sm text-foreground shadow-sm outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {AUDIO_LANGUAGE_OPTIONS.map((option) => (
                        <option key={option.label} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                    <p
                      id="lecture-audio-language-hint"
                      className="text-xs leading-5 text-muted-foreground"
                    >
                      Automatic detection lets the server choose the language.
                      Select a language if you want to set it yourself.
                    </p>
                  </div>

                  <Button
                    type="submit"
                    size="lg"
                    disabled={uploadDisabled}
                    className="w-full sm:w-auto"
                  >
                    {isUploading ? (
                      <Loader2
                        className="animate-spin"
                        aria-hidden="true"
                      />
                    ) : (
                      <Upload aria-hidden="true" />
                    )}
                    {isUploading
                      ? 'Uploading…'
                      : hasExistingAudio
                        ? 'Replace recording'
                        : 'Upload recording'}
                  </Button>
                </div>
              </>
            ) : null}

            {isUploading ? (
              <div className="space-y-3 rounded-xl border border-border/70 bg-muted/25 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p
                    className="text-sm font-medium text-foreground"
                    aria-live="polite"
                  >
                    {progress?.percent !== null &&
                    progress?.percent !== undefined
                      ? `Uploading ${progress.percent}%`
                      : progress && progress.loaded > 0
                        ? `Uploading… ${formatFileSize(progress.loaded)} sent`
                        : 'Starting upload…'}
                  </p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleCancelUpload}
                  >
                    <X aria-hidden="true" />
                    Cancel upload
                  </Button>
                </div>
                <div
                  role="progressbar"
                  aria-label="Upload progress"
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={progress?.percent ?? undefined}
                  aria-valuetext={
                    progress?.percent !== null &&
                    progress?.percent !== undefined
                      ? `${progress.percent}% uploaded`
                      : 'Upload in progress'
                  }
                  className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
                >
                  <div
                    className={
                      progress?.percent !== null &&
                      progress?.percent !== undefined
                        ? 'h-full rounded-full bg-primary transition-[width] duration-200'
                        : 'h-full w-1/3 animate-pulse rounded-full bg-primary'
                    }
                    style={
                      progress?.percent !== null &&
                      progress?.percent !== undefined
                        ? { width: `${progress.percent}%` }
                        : undefined
                    }
                  />
                </div>
                <p className="text-xs leading-5 text-muted-foreground">
                  Keep this page open until the server accepts the recording.
                </p>
              </div>
            ) : null}

            {cancelled ? (
              <FormAlert tone="warning">
                {UPLOAD_CANCELLED_MESSAGE}
              </FormAlert>
            ) : null}

            {uploadErrorInfo && !cancelled ? (
              <FormAlert
                tone={isProcessingConflict ? 'warning' : 'error'}
              >
                <p>{uploadErrorInfo.message}</p>
                {uploadErrorInfo.requestId ? (
                  <p className="mt-1 text-xs opacity-80">
                    Request ID: {uploadErrorInfo.requestId}
                  </p>
                ) : null}
              </FormAlert>
            ) : null}

            {selectedFile && !isUploading ? (
              <p className="flex items-start gap-2 text-xs leading-5 text-muted-foreground">
                <Clock3
                  className="mt-0.5 size-3.5 shrink-0"
                  aria-hidden="true"
                />
                Selected language: {getAudioLanguageLabel(language)}. The
                server validates the real audio format, file signature, and
                duration limit.
              </p>
            ) : null}
          </form>
        ) : null}
      </div>

      {replaceDialogOpen && selectedFile ? (
        <ReplaceAudioDialog
          lectureTitle={lecture.title}
          fileName={selectedFile.name}
          onCancel={() => setReplaceDialogOpen(false)}
          onConfirm={() => {
            setReplaceDialogOpen(false);
            beginUpload();
          }}
        />
      ) : null}
    </section>
  );
}
