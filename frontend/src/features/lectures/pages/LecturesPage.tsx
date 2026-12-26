import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Input,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { subjectService } from '../../subjects/services/subjectService';
import type { Subject } from '../../subjects/types';
import { LectureCard } from '../components/LectureCard';
import { lectureService } from '../services/lectureService';
import type { Lecture } from '../types';
import styles from '../lectures.module.css';

export function LecturesPage() {
  const { subjectId } = useParams<{ subjectId: string }>();

  const [subject, setSubject] = useState<Subject | null>(null);
  const [lectures, setLectures] = useState<Lecture[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const [isFormOpen, setIsFormOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [isCreating, setIsCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    if (!subjectId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const [subjectData, lecturesData] = await Promise.all([
        subjectService.getById(subjectId),
        lectureService.listBySubject(subjectId, { limit: 50, offset: 0 }),
      ]);
      setSubject(subjectData);
      setLectures(lecturesData.items);
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      } else {
        setLoadError(
          new ApiError(0, {
            code: 'request_failed',
            message: err instanceof Error ? err.message : 'Unable to load lectures.',
          }),
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, [subjectId]);

  useEffect(() => {
    void fetchData();
  }, [fetchData]);

  const handleCreateLecture = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!subjectId) return;
    setFormError(null);

    if (!title.trim()) {
      setFormError('Lecture title is required.');
      return;
    }

    setIsCreating(true);
    try {
      const created = await lectureService.create(subjectId, {
        title: title.trim(),
        description: description.trim() || null,
      });
      setLectures((prev) => [created, ...prev]);
      setTitle('');
      setDescription('');
      setIsFormOpen(false);
    } catch (err) {
      setFormError(
        err instanceof ApiError ? err.message : 'Unable to create lecture right now.',
      );
    } finally {
      setIsCreating(false);
    }
  };

  const handleDeleteLecture = async (lecture: Lecture) => {
    if (!window.confirm(`Delete "${lecture.title}" and its audio, transcript, and notes?`)) {
      return;
    }
    setDeletingId(lecture.id);
    try {
      await lectureService.remove(lecture.id);
      setLectures((prev) => prev.filter((l) => l.id !== lecture.id));
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div>
      <nav className={styles.breadcrumb} aria-label="Breadcrumb">
        <Link to="/subjects" className={styles.breadcrumbLink}>
          Subjects
        </Link>
        <span aria-hidden="true">/</span>
        <span>{subject?.name ?? 'Lectures'}</span>
      </nav>

      <PageHeader
        title={subject ? `${subject.name} — Lectures` : 'Lectures'}
        description={
          subject?.description || 'Create a lecture, upload audio, and track transcription.'
        }
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Data</span>}
            {!isFormOpen && (
              <Button onClick={() => setIsFormOpen(true)}>+ New lecture</Button>
            )}
          </>
        }
      />

      {isFormOpen && (
        <Card title="Add lecture" className={styles.formCard}>
          <form className={styles.formGrid} onSubmit={handleCreateLecture} noValidate>
            {formError && (
              <div className="cs-alert cs-alert--error" role="alert">
                {formError}
              </div>
            )}

            <Input
              label="Lecture title"
              name="title"
              placeholder="e.g., Cell structure"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              autoFocus
            />

            <Input
              label="Description (optional)"
              name="description"
              placeholder="Week 1 recording"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />

            <div className={styles.formActions}>
              <Button type="submit" isLoading={isCreating}>
                Create lecture
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  setIsFormOpen(false);
                  setFormError(null);
                }}
                disabled={isCreating}
              >
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      {isLoading ? (
        <Card>
          <LoadingState message="Loading lectures…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load lectures"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchData()}
          />
        </Card>
      ) : lectures.length === 0 ? (
        <Card>
          <EmptyState
            title="No lectures in this subject yet"
            message="Create a lecture entry, then upload an audio file to transcribe and generate study notes."
            action={
              <Button onClick={() => setIsFormOpen(true)}>Create first lecture</Button>
            }
          />
        </Card>
      ) : (
        <div className={styles.lectureList}>
          {lectures.map((lecture) => (
            <LectureCard
              key={lecture.id}
              lecture={lecture}
              onDelete={(l) => void handleDeleteLecture(l)}
              isDeleting={deletingId === lecture.id}
            />
          ))}
        </div>
      )}
    </div>
  );
}
