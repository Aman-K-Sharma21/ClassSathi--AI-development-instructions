import { Ban, Loader2, Plus, Save } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { getErrorMessage, getFieldErrors, isApiError } from '@/lib/errors';
import {
  useCreateSubjectMutation,
  useUpdateSubjectMutation,
} from '../hooks/useSubjects';
import {
  SUBJECT_DESCRIPTION_MAX_LENGTH,
  SUBJECT_NAME_MAX_LENGTH,
  buildCreateSubjectInput,
  buildUpdateSubjectChanges,
  countSubjectCharacters,
  getSubjectColorOptions,
  validateSubjectDescription,
  validateSubjectName,
  type SubjectFieldErrors,
} from '../lib/subjectValidation';
import type { Subject } from '../types';

interface SubjectFormDialogProps {
  mode: 'create' | 'edit';
  subject?: Subject | null;
  onClose: () => void;
  onSaved: (message: string, subject: Subject) => void;
}

export function SubjectFormDialog({
  mode,
  subject = null,
  onClose,
  onSaved,
}: SubjectFormDialogProps) {
  const editingSubject = mode === 'edit' ? subject : null;
  const isEdit = editingSubject !== null;

  const createMutation = useCreateSubjectMutation();
  const updateMutation = useUpdateSubjectMutation();
  const isPending = createMutation.isPending || updateMutation.isPending;
  const activeError = isEdit ? updateMutation.error : createMutation.error;

  const [name, setName] = useState(editingSubject?.name ?? '');
  const [description, setDescription] = useState(
    editingSubject?.description ?? '',
  );
  const [color, setColor] = useState<string | null>(
    editingSubject?.color ?? null,
  );
  const [fieldErrors, setFieldErrors] = useState<SubjectFieldErrors>({});
  const [localError, setLocalError] = useState<string | null>(null);

  const serverFieldErrors = getFieldErrors(activeError);
  const nameConflictMessage =
    isApiError(activeError) && activeError.code === 'subject_name_conflict'
      ? activeError.message
      : null;

  const nameError =
    fieldErrors.name ?? serverFieldErrors.name ?? nameConflictMessage ?? undefined;
  const descriptionError =
    fieldErrors.description ?? serverFieldErrors.description;
  const colorError = serverFieldErrors.color;
  const otherFieldMessage = Object.entries(serverFieldErrors).find(
    ([field]) => !['name', 'description', 'color'].includes(field),
  )?.[1];
  const onlyNameConflict =
    Boolean(nameConflictMessage) &&
    !descriptionError &&
    !colorError &&
    !otherFieldMessage;

  const mutationErrorMessage =
    activeError && !onlyNameConflict
      ? (otherFieldMessage ??
        (nameError || descriptionError || colorError
          ? 'Please check the highlighted fields and try again.'
          : getErrorMessage(
              activeError,
              isEdit
                ? 'Could not update the subject. Please try again.'
                : 'Could not create the subject. Please try again.',
            )))
      : null;
  const formError = localError ?? mutationErrorMessage;

  const colorOptions = getSubjectColorOptions(editingSubject?.color);

  function clearServerErrors() {
    if (createMutation.error) {
      createMutation.reset();
    }
    if (updateMutation.error) {
      updateMutation.reset();
    }
    setLocalError(null);
  }

  function handleNameChange(value: string) {
    setName(value);
    if (fieldErrors.name) {
      setFieldErrors((current) => ({ ...current, name: undefined }));
    }
    clearServerErrors();
  }

  function handleDescriptionChange(value: string) {
    setDescription(value);
    if (fieldErrors.description) {
      setFieldErrors((current) => ({ ...current, description: undefined }));
    }
    clearServerErrors();
  }

  function handleColorChange(value: string | null) {
    setColor(value);
    clearServerErrors();
  }

  function requestClose() {
    if (isPending) {
      return;
    }
    onClose();
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (isPending) {
      return;
    }

    const nameMessage = validateSubjectName(name);
    const descriptionMessage = validateSubjectDescription(description);

    setFieldErrors({
      name: nameMessage ?? undefined,
      description: descriptionMessage ?? undefined,
    });
    setLocalError(null);

    if (nameMessage || descriptionMessage) {
      return;
    }

    const values = { name, description, color };

    if (editingSubject) {
      const changes = buildUpdateSubjectChanges(editingSubject, values);

      if (Object.keys(changes).length === 0) {
        setLocalError('Make at least one change before saving.');
        return;
      }

      updateMutation.mutate(
        { subjectId: editingSubject.id, changes },
        {
          onSuccess: (updated) => {
            onSaved(`Subject “${updated.name}” updated.`, updated);
          },
        },
      );
      return;
    }

    createMutation.mutate(buildCreateSubjectInput(values), {
      onSuccess: (created) => {
        onSaved(`Subject “${created.name}” created.`, created);
      },
    });
  }

  return (
    <Dialog
      open
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          requestClose();
        }
      }}
    >
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>{isEdit ? 'Edit subject' : 'Create subject'}</DialogTitle>
          <DialogDescription>
            {isEdit
              ? 'Update this subject’s name, description, or colour.'
              : 'Add a subject to group related lectures and study tools.'}
          </DialogDescription>
        </DialogHeader>

        {formError ? <FormAlert>{formError}</FormAlert> : null}

        <form onSubmit={handleSubmit} noValidate className="space-y-5">
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="subject-name">Subject name</Label>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {countSubjectCharacters(name.trim())} / {SUBJECT_NAME_MAX_LENGTH}
              </span>
            </div>
            <Input
              id="subject-name"
              name="name"
              value={name}
              onChange={(event) => handleNameChange(event.target.value)}
              placeholder="e.g. Biology"
              autoComplete="off"
              required
              disabled={isPending}
              aria-invalid={nameError ? true : undefined}
              aria-describedby={nameError ? 'subject-name-error' : undefined}
            />
            {nameError ? (
              <p
                id="subject-name-error"
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {nameError}
              </p>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="subject-description">
                Description{' '}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </Label>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {countSubjectCharacters(description.trim())} /{' '}
                {SUBJECT_DESCRIPTION_MAX_LENGTH}
              </span>
            </div>
            <Textarea
              id="subject-description"
              name="description"
              value={description}
              onChange={(event) => handleDescriptionChange(event.target.value)}
              placeholder="What does this subject cover?"
              rows={4}
              disabled={isPending}
              aria-invalid={descriptionError ? true : undefined}
              aria-describedby={
                descriptionError ? 'subject-description-error' : undefined
              }
            />
            {descriptionError ? (
              <p
                id="subject-description-error"
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {descriptionError}
              </p>
            ) : null}
          </div>

          <fieldset className="space-y-3" disabled={isPending}>
            <legend className="text-sm font-medium leading-none text-foreground">
              Colour{' '}
              <span className="font-normal text-muted-foreground">
                (optional)
              </span>
            </legend>
            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <label className="relative inline-flex cursor-pointer">
                <input
                  type="radio"
                  name="subject-color"
                  value=""
                  checked={color === null}
                  onChange={() => handleColorChange(null)}
                  disabled={isPending}
                  className="peer sr-only"
                />
                <span className="flex size-10 items-center justify-center rounded-full border border-dashed border-border bg-muted/40 text-muted-foreground transition peer-checked:border-transparent peer-checked:bg-foreground/10 peer-checked:text-foreground peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-card peer-disabled:opacity-50">
                  <Ban className="size-4" aria-hidden="true" />
                </span>
                <span className="sr-only">No colour</span>
              </label>

              {colorOptions.map((option) => {
                const selected =
                  color !== null &&
                  color.toLowerCase() === option.value.toLowerCase();

                return (
                  <label key={option.value} className="relative inline-flex cursor-pointer">
                    <input
                      type="radio"
                      name="subject-color"
                      value={option.value}
                      checked={selected}
                      onChange={() => handleColorChange(option.value)}
                      disabled={isPending}
                      className="peer sr-only"
                    />
                    <span
                      aria-hidden="true"
                      className="block size-10 rounded-full border-2 border-card shadow-sm ring-1 ring-border transition peer-checked:ring-2 peer-checked:ring-ring peer-checked:ring-offset-2 peer-checked:ring-offset-card peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-focus-visible:ring-offset-card peer-disabled:opacity-50"
                      style={{ backgroundColor: option.value }}
                    />
                    <span className="sr-only">{option.label}</span>
                  </label>
                );
              })}
            </div>
            {colorError ? (
              <p
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {colorError}
              </p>
            ) : null}
          </fieldset>

          <DialogFooter className="pt-1">
            <Button
              type="button"
              variant="outline"
              onClick={requestClose}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : isEdit ? (
                <Save aria-hidden="true" />
              ) : (
                <Plus aria-hidden="true" />
              )}
              {isPending
                ? isEdit
                  ? 'Saving…'
                  : 'Creating…'
                : isEdit
                  ? 'Save changes'
                  : 'Create subject'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
