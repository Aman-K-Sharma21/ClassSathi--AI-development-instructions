import { FileText, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

interface LectureEmptyStateProps {
  subjectName: string;
  onCreate: () => void;
}

export function LectureEmptyState({
  subjectName,
  onCreate,
}: LectureEmptyStateProps) {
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
          <FileText className="size-7" aria-hidden="true" />
        </div>
        <h2 className="relative mt-5 text-balance text-xl font-semibold tracking-[-0.02em] text-foreground sm:text-2xl">
          No lectures in {subjectName} yet
        </h2>
        <p className="relative mt-2 max-w-md text-pretty text-sm leading-6 text-muted-foreground">
          Add the first lecture to this subject. You can add its title,
          description, and recording date now, then open its workspace later.
        </p>
        <Button
          type="button"
          size="lg"
          className="relative mt-6"
          onClick={onCreate}
        >
          <Plus aria-hidden="true" />
          Add your first lecture
        </Button>
        <p className="relative mt-3 text-xs text-muted-foreground">
          Lectures are private to your account.
        </p>
      </CardContent>
    </Card>
  );
}
