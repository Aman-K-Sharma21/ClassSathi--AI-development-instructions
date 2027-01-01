import {
  BookOpen,
  CircleHelp,
  Layers,
  MessageCircle,
  Sparkles,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';

const steps = [
  {
    icon: BookOpen,
    title: 'Start with your lectures',
    description:
      'Group recordings by subject, upload audio, and follow processing in one calm workspace.',
  },
  {
    icon: MessageCircle,
    title: 'Study with context',
    description:
      'Generate notes, take quizzes, ask your AI tutor, and review flashcards from your own material.',
  },
  {
    icon: Layers,
    title: 'Practice over time',
    description:
      'Use spaced repetition and clear evidence to see which topics need more attention.',
  },
  {
    icon: Sparkles,
    title: 'Plan with confidence',
    description:
      'Build a revision plan and track real progress without invented statistics.',
  },
];

export function WorkspaceGuideDialog() {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          aria-label="How ClassSathi works"
          title="How ClassSathi works"
        >
          <CircleHelp aria-hidden="true" />
        </Button>
      </DialogTrigger>

      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>How ClassSathi works</DialogTitle>
          <DialogDescription>
            A simple study loop built around your own lecture material.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 sm:grid-cols-2">
          {steps.map((step) => {
            const Icon = step.icon;

            return (
              <div
                key={step.title}
                className="rounded-xl border border-border/80 bg-muted/35 p-4"
              >
                <div className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <Icon className="size-4" aria-hidden="true" />
                </div>
                <h3 className="mt-3 text-sm font-semibold tracking-[-0.01em] text-foreground">
                  {step.title}
                </h3>
                <p className="mt-1.5 text-xs leading-5 text-muted-foreground">
                  {step.description}
                </p>
              </div>
            );
          })}
        </div>

        <p className="rounded-xl border border-secondary/70 bg-secondary/45 px-4 py-3 text-xs leading-5 text-secondary-foreground">
          The workspace shell is ready. Each learning tool connects to live
          API data in upcoming phases. Nothing here uses sample statistics or
          simulated progress.
        </p>

        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline">
              Close
            </Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
