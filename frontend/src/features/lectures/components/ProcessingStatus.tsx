import { Button, Card } from '../../../components/shared';
import type { LectureProcessingState, ProcessingStatusValue } from '../types';
import { getStatusClass, STATUS_LABELS } from './LectureCard';
import styles from '../lectures.module.css';

const PIPELINE_STEPS: { key: ProcessingStatusValue; label: string }[] = [
  { key: 'queued', label: '1. Queued' },
  { key: 'transcribing', label: '2. Transcribing' },
  { key: 'generating_notes', label: '3. Generating notes' },
  { key: 'indexing', label: '4. Indexing' },
  { key: 'ready', label: '5. Ready' },
];

export interface ProcessingStatusProps {
  status: LectureProcessingState;
  isPolling?: boolean;
  isRetrying?: boolean;
  retryError?: string | null;
  onRefresh: () => void;
  onRetry: () => void;
}

function getGuidanceCopy(state: ProcessingStatusValue): string {
  switch (state) {
    case 'awaiting_upload':
      return 'Select and upload an audio file to begin transcription and notes generation.';
    case 'queued':
      return 'Your audio is queued for the lecture worker. You can stay on this page while status updates automatically, or check back shortly.';
    case 'transcribing':
      return 'Your lecture audio is being transcribed. Longer recordings take a bit more time—please keep waiting or return in a moment.';
    case 'generating_notes':
      return 'Transcript is complete and structured notes are being generated.';
    case 'indexing':
      return 'Notes are generated and lecture chunks are being indexed for the AI tutor.';
    case 'ready':
      return 'Processing is complete. Your transcript and AI-generated notes are ready to study.';
    case 'failed':
      return 'Processing could not complete. You can retry the job below or try uploading a clearer/supported audio file.';
  }
}

export function ProcessingStatus({
  status,
  isPolling = false,
  isRetrying = false,
  retryError = null,
  onRefresh,
  onRetry,
}: ProcessingStatusProps) {
  const current = status.processing_status;
  const activeIndex = PIPELINE_STEPS.findIndex((s) => s.key === current);

  return (
    <Card
      title="Processing status"
      subtitle={`Attempt #${status.processing_attempt} • Stage: ${status.processing_stage}`}
      action={
        <div className={styles.lectureActions}>
          <span className={`${styles.statusPill} ${getStatusClass(current)}`}>
            <span className={styles.statusDot} aria-hidden="true" />
            {STATUS_LABELS[current]}
          </span>
          <Button variant="ghost" size="sm" onClick={onRefresh}>
            Refresh
          </Button>
        </div>
      }
    >
      <ol className={styles.pipelineSteps} aria-label="Lecture processing stages">
        {PIPELINE_STEPS.map((step, idx) => {
          let stepClass = styles.stepItem;
          if (current === 'ready') {
            stepClass = `${styles.stepItem} ${styles.stepDone}`;
          } else if (current === 'failed') {
            if (step.key === status.processing_stage) {
              stepClass = `${styles.stepItem} ${styles.stepFailed}`;
            }
          } else if (activeIndex !== -1) {
            if (idx < activeIndex) {
              stepClass = `${styles.stepItem} ${styles.stepDone}`;
            } else if (idx === activeIndex) {
              stepClass = `${styles.stepItem} ${styles.stepCurrent}`;
            }
          }
          return (
            <li key={step.key} className={stepClass}>
              {step.label}
            </li>
          );
        })}
      </ol>

      <div className={styles.guidanceBox} role="status" aria-live="polite">
        {getGuidanceCopy(current)}
        {isPolling && ' (Auto-checking status…)'}
      </div>

      {current === 'failed' && (
        <div style={{ marginTop: '1rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
          {status.error && (
            <div className="cs-alert cs-alert--error" role="alert">
              <strong>{status.error.code}:</strong> {status.error.message}
            </div>
          )}
          {retryError && (
            <div className="cs-alert cs-alert--error" role="alert">
              {retryError}
            </div>
          )}
          <div>
            <Button onClick={onRetry} isLoading={isRetrying}>
              Retry processing
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
