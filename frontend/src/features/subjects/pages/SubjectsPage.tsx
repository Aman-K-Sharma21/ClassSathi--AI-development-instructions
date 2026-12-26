import { useCallback, useEffect, useMemo, useState } from 'react';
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
import { SubjectCard } from '../components/SubjectCard';
import { SubjectForm } from '../components/SubjectForm';
import { subjectService } from '../services/subjectService';
import type { CreateSubjectPayload, Subject } from '../types';
import styles from '../subjects.module.css';

export function SubjectsPage() {
  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);

  const [searchQuery, setSearchQuery] = useState('');
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [editingSubject, setEditingSubject] = useState<Subject | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const fetchSubjects = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await subjectService.list({ limit: 50, offset: 0 });
      setSubjects(data.items);
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      } else {
        setLoadError(
          new ApiError(0, {
            code: 'request_failed',
            message: err instanceof Error ? err.message : 'Unable to load subjects.',
          }),
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchSubjects();
  }, [fetchSubjects]);

  const filteredSubjects = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return subjects;
    return subjects.filter(
      (s) =>
        s.name.toLowerCase().includes(q) ||
        (s.description && s.description.toLowerCase().includes(q)),
    );
  }, [subjects, searchQuery]);

  const openCreateForm = () => {
    setEditingSubject(null);
    setFormError(null);
    setFieldErrors({});
    setIsFormOpen(true);
  };

  const openEditForm = (subject: Subject) => {
    setEditingSubject(subject);
    setFormError(null);
    setFieldErrors({});
    setIsFormOpen(true);
  };

  const closeForm = () => {
    setIsFormOpen(false);
    setEditingSubject(null);
    setFormError(null);
    setFieldErrors({});
  };

  const handleSave = async (payload: CreateSubjectPayload) => {
    setIsSaving(true);
    setFormError(null);
    setFieldErrors({});
    setActionBanner(null);

    try {
      if (editingSubject) {
        const updated = await subjectService.update(editingSubject.id, payload);
        setSubjects((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
        setActionBanner(
          env.useMockData
            ? `Updated "${updated.name}" in mock demo mode.`
            : `Updated "${updated.name}".`,
        );
      } else {
        const created = await subjectService.create(payload);
        setSubjects((prev) => [created, ...prev]);
        setActionBanner(
          env.useMockData
            ? `Created "${created.name}" in mock demo mode.`
            : `Created "${created.name}".`,
        );
      }
      closeForm();
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(err.message);
        setFieldErrors(err.getFieldErrors());
      } else {
        setFormError('Unable to save subject. Please try again.');
      }
    } finally {
      setIsSaving(false);
    }
  };

  const handleDelete = async (subject: Subject) => {
    const confirmed = window.confirm(
      `Delete "${subject.name}"? This also deletes its lectures, audio, transcripts, and notes.`,
    );
    if (!confirmed) return;

    setDeletingId(subject.id);
    setActionBanner(null);
    try {
      await subjectService.remove(subject.id);
      setSubjects((prev) => prev.filter((s) => s.id !== subject.id));
      if (editingSubject?.id === subject.id) {
        closeForm();
      }
      setActionBanner(
        env.useMockData
          ? `Removed "${subject.name}" from mock demo list.`
          : `Deleted "${subject.name}".`,
      );
    } catch (err) {
      const msg =
        err instanceof ApiError ? err.message : 'Unable to delete subject right now.';
      setFormError(msg);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div>
      <PageHeader
        title="Subjects"
        description="Organize your courses and open a subject to upload lectures, inspect transcripts, and read notes."
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Data</span>}
            {!isFormOpen && (
              <Button onClick={openCreateForm}>+ New subject</Button>
            )}
          </>
        }
      />

      {actionBanner && (
        <div className="cs-alert cs-alert--success" role="status" style={{ marginBottom: '1rem' }}>
          {actionBanner}
        </div>
      )}

      {isFormOpen && (
        <SubjectForm
          initialSubject={editingSubject}
          isSubmitting={isSaving}
          serverError={formError}
          fieldErrors={fieldErrors}
          onSubmit={handleSave}
          onCancel={closeForm}
        />
      )}

      <div className={styles.toolbar}>
        <div className={styles.searchInput}>
          <Input
            label="Filter subjects"
            type="search"
            placeholder="Search by subject name or description..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
        <Button variant="secondary" size="sm" onClick={() => void fetchSubjects()}>
          Refresh
        </Button>
      </div>

      {isLoading ? (
        <Card>
          <LoadingState message="Loading subjects…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load subjects"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchSubjects()}
          />
        </Card>
      ) : filteredSubjects.length === 0 ? (
        <Card>
          <EmptyState
            title={searchQuery ? 'No matching subjects' : 'No subjects yet'}
            message={
              searchQuery
                ? 'Try a different search term or clear your filter.'
                : 'Create your first subject to start uploading lecture recordings and generating notes.'
            }
            action={
              searchQuery ? (
                <Button variant="secondary" onClick={() => setSearchQuery('')}>
                  Clear filter
                </Button>
              ) : (
                <Button onClick={openCreateForm}>Create first subject</Button>
              )
            }
          />
        </Card>
      ) : (
        <div className={styles.subjectGrid}>
          {filteredSubjects.map((subject) => (
            <SubjectCard
              key={subject.id}
              subject={subject}
              onEdit={openEditForm}
              onDelete={(s) => void handleDelete(s)}
              isDeleting={deletingId === subject.id}
            />
          ))}
        </div>
      )}
    </div>
  );
}
