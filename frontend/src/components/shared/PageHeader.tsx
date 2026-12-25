import type { ReactNode } from 'react';

export interface PageHeaderProps {
  title: string;
  description?: string;
  actions?: ReactNode;
}

export function PageHeader({ title, description, actions }: PageHeaderProps) {
  return (
    <header className="cs-page-header">
      <div>
        <h1 className="cs-page-header__title">{title}</h1>
        {description && <p className="cs-page-header__description">{description}</p>}
      </div>
      {actions && <div className="cs-page-header__actions">{actions}</div>}
    </header>
  );
}
