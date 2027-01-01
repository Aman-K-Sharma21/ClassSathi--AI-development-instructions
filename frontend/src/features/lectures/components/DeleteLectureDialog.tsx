import { Loader2, Trash2, TriangleAlert } from 'lucide-react';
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
import { getErrorMessage, isApiError } from '@/lib/errors';
import { useDeleteLectureMutation } from '../hooks/useLectures';
import type { Lecture } from '../types';

interface DeleteLectureDialogProps {
  lecture: Lecture;
  onClose: () => void;
  onDeleted: (lecture: Lecture) => void;
}

export function DeleteLectureDialog({
  lecture,
  onClose,
  onDeleted,
}: DeleteLectureDialogProps) {
  const deleteMutation = useDeleteLectureMutation();
  const isPending = deleteMutation.isPending;
  const error = deleteMutation.error;

  const errorMessage = error
    ? getErrorMessage(
        error,
        'The lecture could not be deleted. Please try again.',
      )
    : null;
  const storageUnavailable =
    isApiError(error) && error.code === 'storage_unavailable';

  function requestClose() {
    if (isPending) {
      return;
    }
    onClose();
  }

  function handleDelete() {
    if (isPending) {
      return;
    }

    deleteMutation.mutate(
      { lectureId: lecture.id, subjectId: lecture.subject_id },
      {
        onSuccess: () => {
          onDeleted(lecture);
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
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="mb-1 flex size-11 items-center justify-center rounded-xl bg-destructive/10 text-destructive">
            <TriangleAlert className="size-5" aria-hidden="true" />
          </div>
          <DialogTitle>Delete “{lecture.title}”?</DialogTitle>
          <DialogDescription>
            This action cannot be undone. Deleting this lecture removes its
            stored audio, transcript, notes, quizzes, flashcards, tutor
            conversations, and transcription records. Revision plan tasks
            that reference this lecture are kept without the lecture link.
            If audio cleanup is unavailable, the lecture stays in place so
            you can try again.
          </DialogDescription>
        </DialogHeader>

        {errorMessage ? (
          <FormAlert>
            <p>{errorMessage}</p>
            {storageUnavailable ? (
              <p className="mt-1 text-xs leading-5">
                The lecture was not deleted. Try again when storage is
                available.
              </p>
            ) : null}
          </FormAlert>
        ) : null}

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={requestClose}
            disabled={isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={handleDelete}
            disabled={isPending}
          >
            {isPending ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Trash2 aria-hidden="true" />
            )}
            {isPending ? 'Deleting…' : 'Delete lecture'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
