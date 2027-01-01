import { Loader2, RefreshCw, WifiOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface SubjectListErrorProps {
  message: string;
  isRetrying: boolean;
  onRetry: () => void;
}

export function SubjectListError({
  message,
  isRetrying,
  onRetry,
}: SubjectListErrorProps) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-4 px-6 py-12 text-center">
        <div className="flex size-12 items-center justify-center rounded-2xl bg-destructive/10 text-destructive">
          <WifiOff className="size-5" aria-hidden="true" />
        </div>
        <div className="space-y-1.5">
          <h2 className="text-base font-semibold tracking-[-0.01em] text-foreground">
            Could not load your subjects
          </h2>
          <p className="mx-auto max-w-md text-sm leading-6 text-muted-foreground">
            {message}
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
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
      </CardContent>
    </Card>
  );
}
