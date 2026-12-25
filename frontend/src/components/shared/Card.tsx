import type { HTMLAttributes, ReactNode } from 'react';

export interface CardProps extends HTMLAttributes<HTMLElement> {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  padded?: boolean;
  children: ReactNode;
}

export function Card({
  title,
  subtitle,
  action,
  padded = true,
  className = '',
  children,
  ...rest
}: CardProps) {
  const classes = ['cs-card', padded ? 'cs-card--padded' : '', className]
    .filter(Boolean)
    .join(' ');

  return (
    <section className={classes} {...rest}>
      {(title || subtitle || action) && (
        <div className="cs-card__header">
          <div>
            {title && <h2 className="cs-card__title">{title}</h2>}
            {subtitle && <p className="cs-card__subtitle">{subtitle}</p>}
          </div>
          {action && <div>{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
}
