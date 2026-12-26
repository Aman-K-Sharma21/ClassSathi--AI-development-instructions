import {
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
  type KeyboardEvent,
} from 'react';
import { Button, Card } from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { lectureService } from '../services/lectureService';
import type { LectureUploadAcceptedData, ProcessingStatusValue } from '../types';
import styles from '../lectures.module.css';

/** Documented 100 MB (decimal) upload limit from docs/api-contract.md Section 5. */
const MAX_AUDIO_BYTES = 100_000_000;

export interface AudioUploaderProps {
  lectureId: string;
  currentStatus: ProcessingStatusValue;
  onUploadAccepted: (accepted: LectureUploadAcceptedData) => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1_000_000) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1_000_000).toFixed(2)} MB`;
}

export function AudioUploader({
  lectureId,
  currentStatus,
  onUploadAccepted,
}: AudioUploaderProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [mockProgress, setMockProgress] = useState<number | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);

  const isBusyProcessing =
    currentStatus === 'queued' ||
    currentStatus === 'transcribing' ||
    currentStatus === 'generating_notes' ||
    currentStatus === 'indexing';

  const validateAndSelectFile = (file: File | null) => {
    setValidationError(null);
    setUploadError(null);
    setStatusNote(null);
    setMockProgress(null);

    if (!file) {
      setSelectedFile(null);
      return;
    }

    if (file.size === 0) {
      setSelectedFile(null);
      setValidationError('Selected file is empty (0 bytes). Choose a valid audio recording.');
      return;
    }

    if (file.size > MAX_AUDIO_BYTES) {
      setSelectedFile(null);
      setValidationError(
        `File exceeds the 100 MB (100,000,000 bytes) maximum size (${formatBytes(file.size)} selected).`,
      );
      return;
    }

    if (file.type && !file.type.startsWith('audio/')) {
      setValidationError(
        `Detected type "${file.type}" may not be an accepted audio format. Final extension/content-type checks are enforced by the backend.`,
      );
    }

    setSelectedFile(file);
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] ?? null;
    validateAndSelectFile(file);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const file = event.dataTransfer.files?.[0] ?? null;
    validateAndSelectFile(file);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      inputRef.current?.click();
    }
  };

  const handleUpload = async () => {
    if (!selectedFile) return;

    setUploadError(null);
    setStatusNote(null);
    setIsUploading(true);

    try {
      if (env.useMockData) {
        setMockProgress(35);
        await new Promise((r) => setTimeout(r, 250));
        setMockProgress(75);
        await new Promise((r) => setTimeout(r, 250));
        setMockProgress(100);
      }

      const accepted = await lectureService.uploadAudio(lectureId, selectedFile);
      onUploadAccepted(accepted);
      setStatusNote(
        env.useMockData
          ? `Demo simulation only: "${selectedFile.name}" was NOT uploaded to a real server. Mock status transitioned to "${accepted.processing_status}".`
          : `Audio accepted by server. Processing status is now "${accepted.processing_status}".`,
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setUploadError(err.message);
      } else {
        setUploadError('Unable to upload audio right now. Please try again.');
      }
    } finally {
      setIsUploading(false);
    }
  };

  return (
    <Card
      title="Upload lecture audio"
      subtitle="Maximum file size: 100 MB (100,000,000 bytes). Exact accepted extensions and duration limits are enforced by the backend."
      action={env.useMockData ? <span className="demo-badge">Mock Mode</span> : undefined}
    >
      <div
        role="button"
        tabIndex={0}
        aria-label="Select an audio file to upload"
        className={[styles.dropzone, isDragging ? styles.dropzoneActive : '']
          .filter(Boolean)
          .join(' ')}
        onClick={() => inputRef.current?.click()}
        onKeyDown={handleKeyDown}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
      >
        <input
          ref={inputRef}
          type="file"
          accept="audio/*"
          className="sr-only"
          onChange={handleFileChange}
          disabled={isUploading}
        />
        <p className={styles.dropzoneTitle}>
          Drag & drop an audio file here, or click to browse
        </p>
        <p className={styles.dropzoneHint}>
          Common audio recordings (e.g., MP3, WAV, M4A) up to 100 MB.
        </p>
      </div>

      {validationError && (
        <div className="cs-alert cs-alert--error" role="alert" style={{ marginTop: '1rem' }}>
          {validationError}
        </div>
      )}

      {selectedFile && (
        <div className={styles.filePreview}>
          <div className={styles.fileMeta}>
            <span className={styles.fileName}>{selectedFile.name}</span>
            <span className={styles.fileSub}>
              Size: {formatBytes(selectedFile.size)} • Type:{' '}
              {selectedFile.type || 'Unknown (server will inspect)'}
            </span>
          </div>
          <div className={styles.lectureActions}>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSelectedFile(null);
                setMockProgress(null);
                if (inputRef.current) inputRef.current.value = '';
              }}
              disabled={isUploading}
            >
              Clear
            </Button>
            <Button
              size="sm"
              onClick={() => void handleUpload()}
              isLoading={isUploading}
              disabled={isBusyProcessing || selectedFile.size > MAX_AUDIO_BYTES}
            >
              {env.useMockData ? 'Simulate upload' : 'Upload audio'}
            </Button>
          </div>
        </div>
      )}

      {isBusyProcessing && (
        <p className="cs-field__hint" style={{ marginTop: '0.75rem' }}>
          Upload is disabled while this lecture is actively processing ({currentStatus}).
        </p>
      )}

      {(isUploading || mockProgress !== null) && (
        <div className={styles.progressWrap} aria-live="polite">
          <span className="cs-field__hint">
            {env.useMockData
              ? `Demo upload progress preview: ${mockProgress ?? 0}% (no real file sent)`
              : 'Uploading audio to server…'}
          </span>
          <div className={styles.progressTrack} role="progressbar" aria-valuenow={mockProgress ?? undefined}>
            <div
              className={[
                styles.progressBar,
                !env.useMockData && isUploading ? styles.progressBarIndeterminate : '',
              ]
                .filter(Boolean)
                .join(' ')}
              style={
                env.useMockData && mockProgress !== null
                  ? { width: `${mockProgress}%` }
                  : undefined
              }
            />
          </div>
        </div>
      )}

      {uploadError && (
        <div className="cs-alert cs-alert--error" role="alert" style={{ marginTop: '1rem' }}>
          {uploadError}
        </div>
      )}

      {statusNote && (
        <div className="cs-alert cs-alert--success" role="status" style={{ marginTop: '1rem' }}>
          {statusNote}
        </div>
      )}
    </Card>
  );
}
