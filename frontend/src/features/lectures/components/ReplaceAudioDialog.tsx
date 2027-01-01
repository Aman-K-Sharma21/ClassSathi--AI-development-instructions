import { TriangleAlert, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

interface ReplaceAudioDialogProps {
  lectureTitle: string;
  fileName: string;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ReplaceAudioDialog({
  lectureTitle,
  fileName,
  onCancel,
  onConfirm,
}: ReplaceAudioDialogProps) {
  return (
    <Dialog
      open
      onOpenChange={(nextOpen) => {
        if (!nextOpen) {
          onCancel();
        }
      }}
    >
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="mb-1 flex size-11 items-center justify-center rounded-xl bg-amber-500/15 text-amber-700 dark:text-amber-300">
            <TriangleAlert className="size-5" aria-hidden="true" />
          </div>
          <DialogTitle>
            Replace the recording for “{lectureTitle}”?
          </DialogTitle>
          <DialogDescription>
            The selected file “{fileName}” will replace the recording that is
            already stored for this lecture. The lecture starts a new
            processing version in the queued state. The old audio file is
            removed after the new upload is saved. Earlier transcript and
            note versions remain stored, but new processing starts from the
            new recording. Your lecture details are kept. If the upload
            fails, the current recording stays in place.
          </DialogDescription>
        </DialogHeader>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button type="button" onClick={onConfirm}>
            <Upload aria-hidden="true" />
            Upload and replace
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
