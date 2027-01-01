import { FileText, RefreshCw, Trash2, Upload } from 'lucide-react';
import {
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from 'react';
import { Button } from '@/components/ui/button';
import { formatFileSize } from '@/lib/formatters';
import { cn } from '@/lib/utils';
import {
  AUDIO_FILE_ACCEPT,
  getAudioFileFormat,
} from '../lib/audioValidation';

interface AudioDropzoneProps {
  selectedFile: File | null;
  disabled?: boolean;
  onFilesSelected: (files: File[]) => void;
  onRemove: () => void;
}

export function AudioDropzone({
  selectedFile,
  disabled = false,
  onFilesSelected,
  onRemove,
}: AudioDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);

  function openPicker() {
    if (disabled) {
      return;
    }
    inputRef.current?.click();
  }

  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';

    if (files.length > 0) {
      onFilesSelected(files);
    }
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!disabled) {
      setIsDragging(true);
    }
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (disabled) {
      return;
    }
    event.dataTransfer.dropEffect = 'copy';
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (disabled) {
      return;
    }

    const nextTarget = event.relatedTarget;

    if (nextTarget instanceof Node && event.currentTarget.contains(nextTarget)) {
      return;
    }

    setIsDragging(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDragging(false);

    if (disabled) {
      return;
    }

    const files = Array.from(event.dataTransfer.files ?? []);

    if (files.length > 0) {
      onFilesSelected(files);
    }
  }

  const format = selectedFile ? getAudioFileFormat(selectedFile.name) : null;

  return (
    <div>
      <input
        ref={inputRef}
        id="lecture-audio-file"
        type="file"
        accept={AUDIO_FILE_ACCEPT}
        onChange={handleInputChange}
        disabled={disabled}
        tabIndex={-1}
        className="sr-only"
        aria-label="Choose an audio file"
      />

      {selectedFile ? (
        <div
          role="group"
          aria-label="Selected audio file"
          className="rounded-2xl border border-primary/20 bg-primary/[0.03] p-4 sm:p-5"
        >
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex min-w-0 items-start gap-3.5">
              <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary ring-1 ring-primary/10">
                <FileText className="size-5" aria-hidden="true" />
              </span>
              <div className="min-w-0 space-y-1.5">
                <p
                  className="truncate text-sm font-semibold text-foreground"
                  title={selectedFile.name}
                >
                  {selectedFile.name}
                </p>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                  <span className="rounded-full border border-border bg-card px-2 py-0.5 text-[11px] font-semibold tracking-wide text-foreground">
                    {format?.shortLabel ?? 'AUDIO'}
                  </span>
                  <span>{formatFileSize(selectedFile.size)}</span>
                  <span aria-hidden="true">·</span>
                  <span className="break-all">
                    {selectedFile.type || 'Audio type not provided by the browser'}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openPicker}
                disabled={disabled}
              >
                <RefreshCw aria-hidden="true" />
                Change file
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                onClick={onRemove}
                disabled={disabled}
              >
                <Trash2 aria-hidden="true" />
                Remove
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <div
          role="group"
          aria-label="Audio file drop zone"
          onDragEnter={handleDragEnter}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={cn(
            'flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-5 py-8 text-center transition-colors sm:py-10',
            isDragging
              ? 'border-primary bg-primary/5'
              : 'border-border bg-muted/20 hover:border-primary/35 hover:bg-muted/30',
            disabled &&
              'cursor-not-allowed opacity-60 hover:border-border hover:bg-muted/20',
          )}
        >
          <span className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
            <Upload className="size-6" aria-hidden="true" />
          </span>
          <p className="mt-4 text-sm font-semibold text-foreground">
            Drag and drop your lecture recording here
          </p>
          <p className="mt-1.5 max-w-md text-xs leading-5 text-muted-foreground">
            MP3, WAV, M4A, or WebM · up to 100 MB
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-4"
            onClick={openPicker}
            disabled={disabled}
          >
            <Upload aria-hidden="true" />
            Browse files
          </Button>
          <p className="mt-3 max-w-md text-[11px] leading-4 text-muted-foreground/80">
            The server checks the real audio format, file signature, and
            duration limit after upload starts.
          </p>
        </div>
      )}
    </div>
  );
}
