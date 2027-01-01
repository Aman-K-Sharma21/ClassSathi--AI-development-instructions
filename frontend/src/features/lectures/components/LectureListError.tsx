import { ArrowLeft, Loader2, RefreshCw, WifiOff } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface LectureListErrorProps {
  title?: string;
  message: string;
  isRetrying?: boolean;
  onRetry?: () => void;
  backToSubjects?: boolean;
}

export function LectureListError({
  title = 'Could not load lectures',
  message,
  isRetrying = false,
  onRetry,
  backToSubjects = false,
}: LectureListErrorProps) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-4 px-6 py-12 text-center">
        <div className="flex size-12 items-center justify-center rounded-2xl bg-destructive/10 text-destructive">
          <WifiOff className="size-5" aria-hidden="true" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-base font-semibold tracking-[-0.01em] text-foreground">
            {title}
          </h2>
          <p className="mx-auto max-w-md text-sm leading-6 text-muted-foreground">
            {message}
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {onRetry ? (
            <Button
              type="button"
              variant={backToSubjects ? 'outline' : 'default'}
              onClick={onRetry}
              disabled={isRetrying}
            >
              {isRetrying ? (
                <Loader2 className="animate-spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              {isRetrying ? 'Trying again…' : 'Try again'}
            </Button>
          ) : null}
          {backToSubjects ? (
            <Button
              asChild
              variant={onRetry ? 'outline' : 'default'}
            >
              <Link to="/subjects">
                <ArrowLeft aria-hidden="true" />
                Back to subjects
              </Link>
            </Button>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
