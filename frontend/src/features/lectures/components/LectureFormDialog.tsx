import { Loader2, Plus, Save } from 'lucide-react';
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
  useCreateLectureMutation,
  useUpdateLectureMutation,
} from '../hooks/useLectures';
import {
  LECTURE_DESCRIPTION_MAX_LENGTH,
  LECTURE_TITLE_MAX_LENGTH,
  PROCESSING_EDIT_MESSAGE,
  buildCreateLectureInput,
  buildUpdateLectureChanges,
  countLectureCharacters,
  formatRecordedAtForInput,
  isLectureProcessingActive,
  validateLectureDescription,
  validateLectureRecordedAt,
  validateLectureTitle,
  type LectureFieldErrors,
  type LectureFormValues,
} from '../lib/lectureValidation';
import type { Lecture } from '../types';

interface LectureFormDialogProps {
  mode: 'create' | 'edit';
  subjectId: string;
  subjectName?: string;
  lecture?: Lecture | null;
  onClose: () => void;
  onSaved: (message: string, lecture: Lecture) => void;
}

export function LectureFormDialog({
  mode,
  subjectId,
  subjectName,
  lecture = null,
  onClose,
  onSaved,
}: LectureFormDialogProps) {
  const editingLecture = mode === 'edit' ? lecture : null;
  const isEdit = editingLecture !== null;
  const editingLocked =
    editingLecture !== null &&
    isLectureProcessingActive(editingLecture.processing_status);

  const createMutation = useCreateLectureMutation();
  const updateMutation = useUpdateLectureMutation();
  const isPending = createMutation.isPending || updateMutation.isPending;
  const activeError = isEdit ? updateMutation.error : createMutation.error;

  const [title, setTitle] = useState(editingLecture?.title ?? '');
  const [description, setDescription] = useState(
    editingLecture?.description ?? '',
  );
  const [recordedAt, setRecordedAt] = useState(
    editingLecture
      ? formatRecordedAtForInput(editingLecture.recorded_at)
      : '',
  );
  const [fieldErrors, setFieldErrors] = useState<LectureFieldErrors>({});
  const [localError, setLocalError] = useState<string | null>(null);

  const serverFieldErrors = getFieldErrors(activeError);
  const titleError = fieldErrors.title ?? serverFieldErrors.title;
  const descriptionError =
    fieldErrors.description ?? serverFieldErrors.description;
  const recordedAtError =
    fieldErrors.recordedAt ?? serverFieldErrors.recorded_at;
  const otherFieldMessage = Object.entries(serverFieldErrors).find(
    ([field]) =>
      !['title', 'description', 'recorded_at'].includes(field),
  )?.[1];
  const isProcessingConflict =
    isApiError(activeError) && activeError.code === 'lecture_processing';

  const mutationErrorMessage = activeError
    ? isProcessingConflict
      ? PROCESSING_EDIT_MESSAGE
      : (otherFieldMessage ??
        (titleError || descriptionError || recordedAtError
          ? 'Please check the highlighted fields and try again.'
          : getErrorMessage(
              activeError,
              isEdit
                ? 'Could not update the lecture. Please try again.'
                : 'Could not create the lecture. Please try again.',
            )))
    : null;
  const formError = localError ?? mutationErrorMessage;
  const warningMessage =
    editingLocked && !formError ? PROCESSING_EDIT_MESSAGE : null;
  const formDisabled = isPending || editingLocked;

  function clearServerErrors() {
    if (createMutation.error) {
      createMutation.reset();
    }
    if (updateMutation.error) {
      updateMutation.reset();
    }
    setLocalError(null);
  }

  function handleTitleChange(value: string) {
    setTitle(value);
    if (fieldErrors.title) {
      setFieldErrors((current) => ({ ...current, title: undefined }));
    }
    clearServerErrors();
  }

  function handleDescriptionChange(value: string) {
    setDescription(value);
    if (fieldErrors.description) {
      setFieldErrors((current) => ({
        ...current,
        description: undefined,
      }));
    }
    clearServerErrors();
  }

  function handleRecordedAtChange(value: string) {
    setRecordedAt(value);
    if (fieldErrors.recordedAt) {
      setFieldErrors((current) => ({
        ...current,
        recordedAt: undefined,
      }));
    }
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

    if (isPending || editingLocked) {
      return;
    }

    const titleMessage = validateLectureTitle(title);
    const descriptionMessage = validateLectureDescription(description);
    const recordedAtMessage = validateLectureRecordedAt(recordedAt);

    setFieldErrors({
      title: titleMessage ?? undefined,
      description: descriptionMessage ?? undefined,
      recordedAt: recordedAtMessage ?? undefined,
    });
    setLocalError(null);

    if (titleMessage || descriptionMessage || recordedAtMessage) {
      return;
    }

    const values: LectureFormValues = { title, description, recordedAt };

    if (editingLecture) {
      const changes = buildUpdateLectureChanges(editingLecture, values);

      if (Object.keys(changes).length === 0) {
        setLocalError('Make at least one change before saving.');
        return;
      }

      updateMutation.mutate(
        { lectureId: editingLecture.id, changes },
        {
          onSuccess: (updated) => {
            onSaved(`Lecture “${updated.title}” updated.`, updated);
          },
        },
      );
      return;
    }

    createMutation.mutate(
      { subjectId, input: buildCreateLectureInput(values) },
      {
        onSuccess: (created) => {
          onSaved(`Lecture “${created.title}” created.`, created);
        },
      },
    );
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
          <DialogTitle>
            {isEdit ? 'Edit lecture' : 'Create lecture'}
          </DialogTitle>
          <DialogDescription>
            {isEdit
              ? 'Update this lecture’s title, description, or recording date.'
              : `Add a lecture to ${
                  subjectName ? `“${subjectName}”` : 'this subject'
                }. You can upload audio after the lecture is created.`}
          </DialogDescription>
        </DialogHeader>

        {formError ? (
          <FormAlert tone={isProcessingConflict ? 'warning' : 'error'}>
            {formError}
          </FormAlert>
        ) : warningMessage ? (
          <FormAlert tone="warning">{warningMessage}</FormAlert>
        ) : null}

        <form onSubmit={handleSubmit} noValidate className="space-y-5">
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="lecture-title">Lecture title</Label>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {countLectureCharacters(title.trim())} /{' '}
                {LECTURE_TITLE_MAX_LENGTH}
              </span>
            </div>
            <Input
              id="lecture-title"
              name="title"
              value={title}
              onChange={(event) => handleTitleChange(event.target.value)}
              placeholder="e.g. Cell structure and function"
              autoComplete="off"
              required
              disabled={formDisabled}
              aria-invalid={titleError ? true : undefined}
              aria-describedby={
                titleError ? 'lecture-title-error' : undefined
              }
            />
            {titleError ? (
              <p
                id="lecture-title-error"
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {titleError}
              </p>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="lecture-description">
                Description{' '}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </Label>
              <span className="text-[11px] tabular-nums text-muted-foreground">
                {countLectureCharacters(description)} /{' '}
                {LECTURE_DESCRIPTION_MAX_LENGTH}
              </span>
            </div>
            <Textarea
              id="lecture-description"
              name="description"
              value={description}
              onChange={(event) =>
                handleDescriptionChange(event.target.value)
              }
              placeholder="What is this lecture about?"
              rows={4}
              disabled={formDisabled}
              aria-invalid={descriptionError ? true : undefined}
              aria-describedby={
                descriptionError
                  ? 'lecture-description-error'
                  : undefined
              }
            />
            {descriptionError ? (
              <p
                id="lecture-description-error"
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {descriptionError}
              </p>
            ) : null}
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-3">
              <Label htmlFor="lecture-recorded-at">
                Recording date and time{' '}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </Label>
              {recordedAt ? (
                <button
                  type="button"
                  onClick={() => handleRecordedAtChange('')}
                  disabled={formDisabled}
                  aria-label="Clear recording date and time"
                  className="rounded-md px-1.5 py-0.5 text-xs font-medium text-primary outline-none transition-colors hover:text-primary/80 focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
                >
                  Clear
                </button>
              ) : null}
            </div>
            <Input
              id="lecture-recorded-at"
              name="recorded_at"
              type="datetime-local"
              value={recordedAt}
              onChange={(event) =>
                handleRecordedAtChange(event.target.value)
              }
              disabled={formDisabled}
              aria-invalid={recordedAtError ? true : undefined}
              aria-describedby={
                recordedAtError
                  ? 'lecture-recorded-at-error'
                  : 'lecture-recorded-at-hint'
              }
            />
            <p
              id="lecture-recorded-at-hint"
              className="text-xs leading-5 text-muted-foreground"
            >
              Uses your local time. It is saved as a UTC timestamp. Leave
              this empty if you do not know when the lecture was recorded.
            </p>
            {recordedAtError ? (
              <p
                id="lecture-recorded-at-error"
                role="alert"
                className="text-xs font-medium leading-5 text-destructive"
              >
                {recordedAtError}
              </p>
            ) : null}
          </div>

          <DialogFooter className="pt-1">
            <Button
              type="button"
              variant="outline"
              onClick={requestClose}
              disabled={isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={formDisabled}>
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
                  : 'Create lecture'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
