import {
  CheckCircle2,
  CircleAlert,
  Loader2,
  Upload,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { isLectureProcessingActive } from '../lib/lectureValidation';
import type { LectureProcessingStatus } from '../types';

interface LectureStatusMeta {
  label: string;
  icon: LucideIcon;
  className: string;
}

const STATUS_META: Record<LectureProcessingStatus, LectureStatusMeta> = {
  awaiting_upload: {
    label: 'Awaiting upload',
    icon: Upload,
    className: 'border-border bg-muted/60 text-muted-foreground',
  },
  queued: {
    label: 'Queued',
    icon: Loader2,
    className: 'border-primary/20 bg-primary/10 text-primary',
  },
  transcribing: {
    label: 'Transcribing',
    icon: Loader2,
    className: 'border-primary/25 bg-primary/10 text-primary',
  },
  generating_notes: {
    label: 'Generating notes',
    icon: Loader2,
    className: 'border-secondary bg-secondary/55 text-secondary-foreground',
  },
  indexing: {
    label: 'Indexing',
    icon: Loader2,
    className: 'border-secondary bg-secondary/55 text-secondary-foreground',
  },
  ready: {
    label: 'Ready',
    icon: CheckCircle2,
    className: 'border-secondary bg-secondary/55 text-secondary-foreground',
  },
  failed: {
    label: 'Failed',
    icon: CircleAlert,
    className: 'border-destructive/25 bg-destructive/10 text-destructive',
  },
};

interface LectureStatusBadgeProps {
  status: LectureProcessingStatus;
  className?: string;
}

export function LectureStatusBadge({
  status,
  className,
}: LectureStatusBadgeProps) {
  const meta = STATUS_META[status];
  const Icon = meta.icon;
  const isActive = isLectureProcessingActive(status);

  return (
    <Badge
      variant="outline"
      className={cn('px-2.5 py-1', meta.className, className)}
    >
      <Icon
        className={cn(isActive && 'animate-spin')}
        aria-hidden="true"
      />
      {meta.label}
    </Badge>
  );
}
