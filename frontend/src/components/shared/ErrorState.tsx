import { Button } from './Button';

export interface ErrorStateProps {
  title?: string;
  message: string;
  requestId?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
}

export function ErrorState({
  title = 'Something went wrong',
  message,
  requestId,
  onRetry,
  retryLabel = 'Try again',
}: ErrorStateProps) {
  return (
    <div className="cs-state" role="alert">
      <div className="cs-state__icon cs-state__icon--error" aria-hidden="true">
        !
      </div>
      <h3 className="cs-state__title">{title}</h3>
      <p className="cs-state__message">{message}</p>
      {requestId && (
        <p className="cs-field__hint">
          Request ID: <span className="cs-code">{requestId}</span>
        </p>
      )}
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          {retryLabel}
        </Button>
      )}
    </div>
  );
}
