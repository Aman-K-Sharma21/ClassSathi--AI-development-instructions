import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { lectureService } from '../../lectures/services/lectureService';
import type { Lecture } from '../../lectures/types';
import { NoteViewer } from '../components/NoteViewer';
import { notesService } from '../services/notesService';
import type { LectureNote } from '../types';
import styles from '../notes.module.css';

export function NotesPage() {
  const { lectureId } = useParams<{ lectureId: string }>();

  const [lecture, setLecture] = useState<Lecture | null>(null);
  const [notes, setNotes] = useState<LectureNote[]>([]);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const [isGenerating, setIsGenerating] = useState(false);
  const [generateMessage, setGenerateMessage] = useState<string | null>(null);
  const [generateError, setGenerateError] = useState<string | null>(null);

  const fetchNotes = useCallback(async () => {
    if (!lectureId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const [lec, notesPage] = await Promise.all([
        lectureService.getById(lectureId),
        notesService.listByLecture(lectureId, { limit: 20, offset: 0 }),
      ]);
      setLecture(lec);
      setNotes(notesPage.items);
      setSelectedIndex(0);
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      } else {
        setLoadError(
          new ApiError(0, {
            code: 'request_failed',
            message: err instanceof Error ? err.message : 'Unable to load notes.',
          }),
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, [lectureId]);

  useEffect(() => {
    void fetchNotes();
  }, [fetchNotes]);

  const handleRegenerate = async () => {
    if (!lectureId) return;
    setIsGenerating(true);
    setGenerateMessage(null);
    setGenerateError(null);
    try {
      const accepted = await notesService.regenerate(lectureId, {
        include_definitions: true,
      });
      setGenerateMessage(
        env.useMockData
          ? `Demo simulation only: notes regeneration request mocked (status "${accepted.status}"). No real AI job was started.`
          : `Notes regeneration queued (${accepted.status}). Check lecture processing status for updates.`,
      );
    } catch (err) {
      setGenerateError(
        err instanceof ApiError
          ? err.message
          : 'Unable to request notes regeneration right now.',
      );
    } finally {
      setIsGenerating(false);
    }
  };

  const activeNote = notes[selectedIndex] ?? null;

  return (
    <div>
      <nav className={styles.breadcrumb} aria-label="Breadcrumb">
        <Link to="/subjects" className={styles.breadcrumbLink}>
          Subjects
        </Link>
        <span aria-hidden="true">/</span>
        {lecture && (
          <>
            <Link
              to={`/subjects/${lecture.subject_id}/lectures`}
              className={styles.breadcrumbLink}
            >
              Lectures
            </Link>
            <span aria-hidden="true">/</span>
            <Link to={`/lectures/${lecture.id}`} className={styles.breadcrumbLink}>
              {lecture.title}
            </Link>
            <span aria-hidden="true">/</span>
          </>
        )}
        <span>Notes</span>
      </nav>

      <PageHeader
        title={lecture ? `${lecture.title} — Notes` : 'Lecture Notes'}
        description="Structured summary, key points, definitions, and transcript source timestamps."
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock AI Notes</span>}
            <Button
              variant="secondary"
              onClick={() => void handleRegenerate()}
              isLoading={isGenerating}
            >
              Regenerate notes
            </Button>
            {lectureId && (
              <Link
                to={`/lectures/${lectureId}`}
                className="cs-btn cs-btn--ghost cs-btn--md"
              >
                ← Lecture details
              </Link>
            )}
          </>
        }
      />

      {generateError && (
        <div className="cs-alert cs-alert--error" role="alert" style={{ marginBottom: '1rem' }}>
          {generateError}
        </div>
      )}

      {generateMessage && (
        <div className="cs-alert cs-alert--success" role="status" style={{ marginBottom: '1rem' }}>
          {generateMessage}
        </div>
      )}

      {isLoading ? (
        <Card>
          <LoadingState message="Loading notes…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load notes"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchNotes()}
          />
        </Card>
      ) : !activeNote ? (
        <Card>
          <EmptyState
            title="No notes generated yet"
            message="Once lecture transcription completes, generated notes will appear here. You can also request notes generation if the transcript is ready."
            action={
              <Button onClick={() => void handleRegenerate()} isLoading={isGenerating}>
                Generate notes
              </Button>
            }
          />
        </Card>
      ) : (
        <>
          {notes.length > 1 && (
            <div className={styles.toolbar}>
              <div className={styles.versionTabs} role="tablist" aria-label="Notes versions">
                {notes.map((n, idx) => (
                  <Button
                    key={n.id}
                    variant={idx === selectedIndex ? 'primary' : 'secondary'}
                    size="sm"
                    onClick={() => setSelectedIndex(idx)}
                  >
                    Version {notes.length - idx}
                  </Button>
                ))}
              </div>
            </div>
          )}

          <NoteViewer note={activeNote} />
        </>
      )}
    </div>
  );
}
