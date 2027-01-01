import {
  BookOpen,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
  Target,
} from 'lucide-react';
import type { ReactNode } from 'react';
import { useTheme } from '@/app/providers';
import { BrandMark } from '@/components/shared/BrandMark';
import { Button } from '@/components/ui/button';

const highlights = [
  {
    icon: BookOpen,
    title: 'Your lectures, organized',
    description: 'Keep recordings in subjects and turn them into clear notes.',
  },
  {
    icon: Sparkles,
    title: 'Practice with context',
    description: 'Ask your tutor, take quizzes, and review flashcards.',
  },
  {
    icon: Target,
    title: 'Progress you can trust',
    description: 'See real study activity and plan your revision calmly.',
  },
];

export function AuthLayout({ children }: { children: ReactNode }) {
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === 'dark';

  return (
    <div className="relative min-h-dvh bg-background text-foreground lg:grid lg:grid-cols-[1.05fr_0.95fr]">
      <aside className="relative hidden overflow-hidden bg-sidebar text-sidebar-foreground lg:flex lg:flex-col lg:justify-between lg:p-10 xl:p-14">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 -top-24 size-96 rounded-full bg-primary/25 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-32 -left-20 size-96 rounded-full bg-secondary/15 blur-3xl"
        />

        <div className="relative">
          <BrandMark />
        </div>

        <div className="relative max-w-lg space-y-6 py-10">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-sidebar-primary">
            Your learning, in one calm place
          </p>
          <h1 className="text-balance text-4xl font-semibold leading-[1.1] tracking-[-0.035em] xl:text-[2.75rem]">
            A calmer way to learn from your own lectures.
          </h1>
          <p className="text-pretty text-sm leading-6 text-sidebar-foreground/70">
            ClassSathi turns your recordings into clear notes, focused practice,
            and a revision plan you can follow.
          </p>

          <ul className="space-y-4 pt-2">
            {highlights.map((item) => {
              const Icon = item.icon;

              return (
                <li key={item.title} className="flex items-start gap-3.5">
                  <span className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl bg-sidebar-accent text-sidebar-primary ring-1 ring-white/10">
                    <Icon className="size-4" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-sidebar-foreground">
                      {item.title}
                    </p>
                    <p className="mt-0.5 text-xs leading-5 text-sidebar-foreground/60">
                      {item.description}
                    </p>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>

        <p className="relative flex items-center gap-2 text-xs text-sidebar-foreground/55">
          <ShieldCheck className="size-4 shrink-0" aria-hidden="true" />
          Your study material is private to your account.
        </p>
      </aside>

      <main className="flex min-h-dvh flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-sidebar-border bg-sidebar px-4 py-3 lg:border-transparent lg:bg-transparent lg:px-8 lg:py-5">
          <BrandMark className="lg:hidden" />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={() => setTheme(isDark ? 'light' : 'dark')}
            aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
            title={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
            className="ml-auto text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground lg:text-foreground lg:hover:bg-accent lg:hover:text-accent-foreground"
          >
            {isDark ? (
              <Sun aria-hidden="true" />
            ) : (
              <Moon aria-hidden="true" />
            )}
          </Button>
        </header>

        <div className="flex flex-1 items-center justify-center px-4 py-8 sm:px-6 lg:px-10 lg:py-10">
          <div className="animate-rise-in w-full max-w-md">{children}</div>
        </div>

        <footer className="px-4 pb-5 text-center text-xs text-muted-foreground sm:px-6 lg:px-10">
          ClassSathi — Your AI-Powered Classroom Learning Companion
        </footer>
      </main>
    </div>
  );
}
