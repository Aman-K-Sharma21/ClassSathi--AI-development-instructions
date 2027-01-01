import { Library, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface SubjectEmptyStateProps {
  onCreate: () => void;
}

export function SubjectEmptyState({ onCreate }: SubjectEmptyStateProps) {
  return (
    <Card className="overflow-hidden">
      <CardContent className="relative flex flex-col items-center px-6 py-12 text-center sm:py-16">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-20 -top-20 size-56 rounded-full bg-primary/10 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-24 -left-16 size-56 rounded-full bg-secondary/35 blur-3xl dark:bg-secondary/20"
        />

        <div className="relative flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
          <Library className="size-7" aria-hidden="true" />
        </div>
        <h2 className="relative mt-5 text-balance text-xl font-semibold tracking-[-0.02em] text-foreground sm:text-2xl">
          Your library is ready for its first subject
        </h2>
        <p className="relative mt-2 max-w-md text-pretty text-sm leading-6 text-muted-foreground">
          Start with a course, unit, or topic. Create a subject, then add your
          lectures to keep everything organized in one calm place.
        </p>
        <Button
          type="button"
          size="lg"
          className="relative mt-6"
          onClick={onCreate}
        >
          <Plus aria-hidden="true" />
          Create your first subject
        </Button>
        <p className="relative mt-3 text-xs text-muted-foreground">
          Subjects are private to your account.
        </p>
      </CardContent>
    </Card>
  );
}
