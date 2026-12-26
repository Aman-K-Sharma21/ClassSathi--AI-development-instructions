import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Card, ErrorState, LoadingState, PageHeader } from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { AudioUploader } from '../components/AudioUploader';
import { ProcessingStatus } from '../components/ProcessingStatus';
import { TranscriptViewer } from '../components/TranscriptViewer';
import { lectureService } from '../services/lectureService';
import type {
  Lecture,
  LectureProcessingState,
  LectureTranscript,
  LectureUploadAcceptedData,
} from '../types';
import styles from '../lectures.module.css';

const ACTIVE_POLL_STATUSES = new Set([
  'queued',
  'transcribing',
  'generating_notes',
  'indexing',
]);

export function LectureDetailsPage() {
  const { lectureId } = useParams<{ lectureId: string }>();

  const [lecture, setLecture] = useState<Lecture | null>(null);
  const [processing, setProcessing] = useState<LectureProcessingState | null>(null);
  const [transcript, setTranscript] = useState<LectureTranscript | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [isLoadingTranscript, setIsLoadingTranscript] = useState(false);
  const [transcriptError, setTranscriptError] = useState<string | null>(null);
  const [isRetrying, setIsRetrying] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);

  const fetchTranscript = useCallback(async (id: string) => {
    setIsLoadingTranscript(true);
    setTranscriptError(null);
    try {
      const data = await lectureService.getTranscript(id);
      setTranscript(data);
    } catch (err) {
      setTranscriptError(
        err instanceof ApiError ? err.message : 'Unable to load transcript.',
      );
    } finally {
      setIsLoadingTranscript(false);
    }
  }, []);

  const fetchLectureAndStatus = useCallback(async () => {
    if (!lectureId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const [lec, proc] = await Promise.all([
        lectureService.getById(lectureId),
        lectureService.getProcessingStatus(lectureId),
      ]);
      setLecture(lec);
      setProcessing(proc);
      if (proc.processing_status === 'ready') {
        await fetchTranscript(lectureId);
      } else {
        setTranscript(null);
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      } else {
        setLoadError(
          new ApiError(0, {
            code: 'request_failed',
            message: err instanceof Error ? err.message : 'Unable to load lecture details.',
          }),
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, [lectureId, fetchTranscript]);

  useEffect(() => {
    void fetchLectureAndStatus();
  }, [fetchLectureAndStatus]);

  const refreshStatusOnly = useCallback(async () => {
    if (!lectureId) return;
    try {
      const proc = await lectureService.getProcessingStatus(lectureId);
      setProcessing(proc);
      setLecture((prev) =>
        prev ? { ...prev, processing_status: proc.processing_status } : prev,
      );
      if (proc.processing_status === 'ready') {
        await fetchTranscript(lectureId);
      }
    } catch {
      // Keep current view; user can manually refresh.
    }
  }, [lectureId, fetchTranscript]);

  // Bounded backoff polling only while actively processing in live mode
  useEffect(() => {
    if (env.useMockData || !lectureId || !processing) {
      return;
    }
    if (!ACTIVE_POLL_STATUSES.has(processing.processing_status)) {
      return;
    }
    const timer = window.setTimeout(() => {
      void refreshStatusOnly();
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [lectureId, processing, refreshStatusOnly]);

  const handleUploadAccepted = (accepted: LectureUploadAcceptedData) => {
    setProcessing({
      lecture_id: accepted.lecture_id,
      processing_status: accepted.processing_status,
      processing_stage: accepted.processing_stage,
      processing_attempt: accepted.processing_attempt,
      processing_updated_at: new Date().toISOString(),
      error: null,
    });
    setLecture((prev) =>
      prev ? { ...prev, processing_status: accepted.processing_status } : prev,
    );
  };

  const handleRetryProcessing = async () => {
    if (!lectureId) return;
    setIsRetrying(true);
    setRetryError(null);
    try {
      const accepted = await lectureService.retryProcessing(lectureId);
      handleUploadAccepted(accepted);
    } catch (err) {
      setRetryError(
        err instanceof ApiError ? err.message : 'Unable to retry processing right now.',
      );
    } finally {
      setIsRetrying(false);
    }
  };

  if (isLoading) {
    return (
      <Card>
        <LoadingState message="Loading lecture details…" />
      </Card>
    );
  }

  if (loadError || !lecture || !processing) {
    return (
      <Card>
        <ErrorState
          title="Could not load lecture"
          message={loadError?.message ?? 'Lecture details are unavailable.'}
          requestId={loadError?.requestId}
          onRetry={() => void fetchLectureAndStatus()}
        />
      </Card>
    );
  }

  const isPolling = !env.useMockData && ACTIVE_POLL_STATUSES.has(processing.processing_status);

  return (
    <div>
      <nav className={styles.breadcrumb} aria-label="Breadcrumb">
        <Link to="/subjects" className={styles.breadcrumbLink}>
          Subjects
        </Link>
        <span aria-hidden="true">/</span>
        <Link
          to={`/subjects/${lecture.subject_id}/lectures`}
          className={styles.breadcrumbLink}
        >
          Lectures
        </Link>
        <span aria-hidden="true">/</span>
        <span>{lecture.title}</span>
      </nav>

      <PageHeader
        title={lecture.title}
        description={lecture.description || 'Upload audio, monitor processing, and read the transcript.'}
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Data</span>}
            <Link
              to={`/lectures/${lecture.id}/notes`}
              className="cs-btn cs-btn--primary cs-btn--md"
            >
              View notes →
            </Link>
          </>
        }
      />

      <div className={styles.detailsLayout}>
        <AudioUploader
          lectureId={lecture.id}
          currentStatus={processing.processing_status}
          onUploadAccepted={handleUploadAccepted}
        />

        <ProcessingStatus
          status={processing}
          isPolling={isPolling}
          isRetrying={isRetrying}
          retryError={retryError}
          onRefresh={() => void refreshStatusOnly()}
          onRetry={() => void handleRetryProcessing()}
        />
      </div>

      <TranscriptViewer
        transcript={transcript}
        processingStatus={processing.processing_status}
        isLoading={isLoadingTranscript}
        error={transcriptError}
        onRetry={() => void fetchTranscript(lecture.id)}
      />
    </div>
  );
}
