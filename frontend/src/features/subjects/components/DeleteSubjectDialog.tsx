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
import { getErrorMessage } from '@/lib/errors';
import { useDeleteSubjectMutation } from '../hooks/useSubjects';
import type { Subject } from '../types';

interface DeleteSubjectDialogProps {
  subject: Subject;
  onClose: () => void;
  onDeleted: (subject: Subject) => void;
}

export function DeleteSubjectDialog({
  subject,
  onClose,
  onDeleted,
}: DeleteSubjectDialogProps) {
  const deleteMutation = useDeleteSubjectMutation();
  const isPending = deleteMutation.isPending;

  const errorMessage = deleteMutation.error
    ? getErrorMessage(
        deleteMutation.error,
        'The subject could not be deleted. Please try again.',
      )
    : null;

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

    deleteMutation.mutate(subject.id, {
      onSuccess: () => {
        onDeleted(subject);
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
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="mb-1 flex size-11 items-center justify-center rounded-xl bg-destructive/10 text-destructive">
            <TriangleAlert className="size-5" aria-hidden="true" />
          </div>
          <DialogTitle>Delete “{subject.name}”?</DialogTitle>
          <DialogDescription>
            This action cannot be undone. Deleting this subject also removes its
            lectures, transcripts, notes, quizzes, flashcards, and stored audio.
            Revision plans that reference this subject are kept without the
            subject link.
          </DialogDescription>
        </DialogHeader>

        {errorMessage ? <FormAlert>{errorMessage}</FormAlert> : null}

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
            {isPending ? 'Deleting…' : 'Delete subject'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
