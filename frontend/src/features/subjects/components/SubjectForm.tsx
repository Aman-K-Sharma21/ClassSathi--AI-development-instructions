import { useEffect, useId, useState, type FormEvent } from 'react';
import { Button, Card, Input } from '../../../components/shared';
import type { CreateSubjectPayload, Subject } from '../types';
import styles from '../subjects.module.css';

const PRESET_COLORS = [
  '#2563EB',
  '#2E7D32',
  '#7C3AED',
  '#D97706',
  '#DC2626',
  '#0891B2',
];

export interface SubjectFormProps {
  initialSubject?: Subject | null;
  isSubmitting?: boolean;
  serverError?: string | null;
  fieldErrors?: Record<string, string>;
  onSubmit: (payload: CreateSubjectPayload) => Promise<void> | void;
  onCancel: () => void;
}

export function SubjectForm({
  initialSubject = null,
  isSubmitting = false,
  serverError = null,
  fieldErrors = {},
  onSubmit,
  onCancel,
}: SubjectFormProps) {
  const isEditing = initialSubject !== null;
  const descId = useId();

  const [name, setName] = useState(initialSubject?.name ?? '');
  const [description, setDescription] = useState(initialSubject?.description ?? '');
  const [color, setColor] = useState(initialSubject?.color ?? PRESET_COLORS[0]);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    setName(initialSubject?.name ?? '');
    setDescription(initialSubject?.description ?? '');
    setColor(initialSubject?.color ?? PRESET_COLORS[0]);
    setLocalError(null);
  }, [initialSubject]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setLocalError(null);

    const trimmedName = name.trim();
    if (!trimmedName) {
      setLocalError('Subject name is required.');
      return;
    }
    if (trimmedName.length > 120) {
      setLocalError('Subject name must be 120 characters or fewer.');
      return;
    }

    await onSubmit({
      name: trimmedName,
      description: description.trim() || null,
      color: color.trim() || null,
    });
  };

  const nameError = localError || fieldErrors.name;

  return (
    <Card
      title={isEditing ? `Edit "${initialSubject.name}"` : 'Create a new subject'}
      subtitle="Organize your lectures, transcripts, notes, and quizzes under a subject."
      className={styles.formWrapper}
    >
      <form className={styles.formGrid} onSubmit={handleSubmit} noValidate>
        {serverError && (
          <div className="cs-alert cs-alert--error" role="alert">
            {serverError}
          </div>
        )}

        <Input
          label="Subject name"
          name="name"
          placeholder="e.g., Biology"
          value={name}
          onChange={(e) => setName(e.target.value)}
          error={nameError}
          required
          autoFocus
        />

        <div className="cs-field">
          <label htmlFor={descId} className="cs-field__label">
            Description (optional)
          </label>
          <textarea
            id={descId}
            name="description"
            className={styles.textarea}
            placeholder="Short summary of the course or topics covered..."
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
          {fieldErrors.description && (
            <span className="cs-field__error" role="alert">
              {fieldErrors.description}
            </span>
          )}
        </div>

        <div className="cs-field">
          <span className="cs-field__label">Accent color</span>
          <div className={styles.colorPickerRow} role="radiogroup" aria-label="Subject color">
            {PRESET_COLORS.map((swatch) => {
              const selected = color.toLowerCase() === swatch.toLowerCase();
              return (
                <button
                  key={swatch}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  aria-label={`Select color ${swatch}`}
                  className={[
                    styles.swatchBtn,
                    selected ? styles.swatchBtnActive : '',
                  ]
                    .filter(Boolean)
                    .join(' ')}
                  style={{ backgroundColor: swatch }}
                  onClick={() => setColor(swatch)}
                />
              );
            })}
          </div>
        </div>

        <div className={styles.formActions}>
          <Button type="submit" isLoading={isSubmitting}>
            {isEditing ? 'Save changes' : 'Create subject'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={isSubmitting}>
            Cancel
          </Button>
        </div>
      </form>
    </Card>
  );
}
