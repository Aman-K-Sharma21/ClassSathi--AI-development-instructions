import type { ReactNode } from 'react';

export interface PageHeaderProps {
  title: string;
  eyebrow?: string;
  description?: string;
  actions?: ReactNode;
}

export function PageHeader({ title, eyebrow, description, actions }: PageHeaderProps) {
  return (
    <header className="cs-page-header">
      <div>
        {eyebrow && <p className="cs-page-header__eyebrow">{eyebrow}</p>}
        <h1 className="cs-page-header__title">{title}</h1>
        {description && <p className="cs-page-header__description">{description}</p>}
      </div>
      {actions && <div className="cs-page-header__actions">{actions}</div>}
    </header>
  );
}
