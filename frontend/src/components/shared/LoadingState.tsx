export interface LoadingStateProps {
  message?: string;
}

export function LoadingState({ message = 'Loading…' }: LoadingStateProps) {
  return (
    <div className="cs-state" role="status" aria-live="polite">
      <div className="cs-spinner" aria-hidden="true" />
      <p className="cs-state__message">{message}</p>
    </div>
  );
}
