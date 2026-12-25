import type { ReactNode } from 'react';

export interface EmptyStateProps {
  title: string;
  message: string;
  action?: ReactNode;
}

export function EmptyState({ title, message, action }: EmptyStateProps) {
  return (
    <div className="cs-state">
      <div className="cs-state__icon cs-state__icon--empty" aria-hidden="true">
        ○
      </div>
      <h3 className="cs-state__title">{title}</h3>
      <p className="cs-state__message">{message}</p>
      {action && <div>{action}</div>}
    </div>
  );
}
