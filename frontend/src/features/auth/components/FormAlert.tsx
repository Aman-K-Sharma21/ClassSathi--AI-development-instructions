import { CircleAlert, Info } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

interface FormAlertProps {
  tone?: 'error' | 'warning' | 'info';
  children: ReactNode;
}

export function FormAlert({ tone = 'error', children }: FormAlertProps) {
  const isError = tone === 'error';
  const Icon = isError ? CircleAlert : Info;

  return (
    <div
      role={isError ? 'alert' : 'status'}
      className={cn(
        'flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-sm leading-5',
        isError
          ? 'border-destructive/30 bg-destructive/10 text-destructive'
          : tone === 'warning'
            ? 'border-amber-500/35 bg-amber-500/10 text-amber-800 dark:text-amber-200'
            : 'border-secondary bg-secondary/45 text-secondary-foreground',
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
