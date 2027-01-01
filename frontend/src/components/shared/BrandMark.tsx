import { GraduationCap } from 'lucide-react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/utils';

interface BrandMarkProps {
  showText?: boolean;
  className?: string;
  onClick?: () => void;
}

export function BrandMark({
  showText = true,
  className,
  onClick,
}: BrandMarkProps) {
  return (
    <Link
      to="/dashboard"
      onClick={onClick}
      aria-label="ClassSathi home"
      className={cn(
        'group inline-flex min-w-0 items-center gap-3 rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring',
        className,
      )}
    >
      <span className="relative flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-sm ring-1 ring-white/15 transition-transform duration-200 group-hover:-translate-y-0.5">
        <GraduationCap className="size-5" strokeWidth={2.1} aria-hidden="true" />
      </span>
      {showText ? (
        <span className="flex min-w-0 flex-col">
          <span className="truncate text-[15px] font-semibold tracking-[-0.01em] text-sidebar-foreground">
            ClassSathi
          </span>
          <span className="truncate text-[10px] font-medium uppercase tracking-[0.18em] text-sidebar-foreground/45">
            Learn with clarity
          </span>
        </span>
      ) : null}
    </Link>
  );
}
