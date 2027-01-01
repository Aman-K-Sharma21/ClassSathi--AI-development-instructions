import { ArrowLeft, Check, Clock, Sparkles } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';

interface FeaturePlaceholderProps {
  icon: LucideIcon;
  eyebrow: string;
  title: string;
  description: string;
  capabilities: string[];
}

export function FeaturePlaceholder({
  icon: Icon,
  eyebrow,
  title,
  description,
  capabilities,
}: FeaturePlaceholderProps) {
  return (
    <div className="animate-rise-in space-y-7">
      <PageHeader
        eyebrow={eyebrow}
        title={title}
        description={description}
        actions={
          <Badge variant="secondary">
            <Clock aria-hidden="true" />
            Coming soon
          </Badge>
        }
      />

      <Card className="overflow-hidden">
        <CardContent className="p-0">
          <div className="grid lg:grid-cols-[1.15fr_0.85fr]">
            <div className="flex flex-col justify-between gap-8 p-6 sm:p-8">
              <div className="space-y-5">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/15">
                  <Icon className="size-6" aria-hidden="true" />
                </div>
                <div className="space-y-2.5">
                  <h2 className="text-balance text-xl font-semibold tracking-[-0.02em] text-foreground">
                    This workspace is being prepared
                  </h2>
                  <p className="max-w-xl text-pretty text-sm leading-6 text-muted-foreground">
                    The interface is ready, but the live integration is not
                    connected yet. No sample data, simulated progress, or fake
                    results are shown here.
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <Button asChild variant="outline">
                  <Link to="/dashboard">
                    <ArrowLeft aria-hidden="true" />
                    Back to dashboard
                  </Link>
                </Button>
                <p className="text-xs leading-5 text-muted-foreground">
                  Live data will appear here once this feature is connected.
                </p>
              </div>
            </div>

            <div className="border-t border-border/70 bg-muted/35 p-6 sm:p-8 lg:border-l lg:border-t-0">
              <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                <Sparkles
                  className="size-3.5 text-secondary-foreground"
                  aria-hidden="true"
                />
                Planned for this space
              </div>
              <ul className="mt-5 space-y-4">
                {capabilities.map((capability) => (
                  <li
                    key={capability}
                    className="flex items-start gap-3 text-sm leading-5 text-foreground"
                  >
                    <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
                      <Check className="size-3" aria-hidden="true" />
                    </span>
                    <span>{capability}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
