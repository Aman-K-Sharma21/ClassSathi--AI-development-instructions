import { Skeleton } from '@/components/ui/skeleton';

export function SubjectListSkeleton() {
  return (
    <div role="status" aria-label="Loading subjects" className="space-y-5">
      <span className="sr-only">Loading your subjects…</span>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }).map((_, index) => (
          <div
            key={index}
            className="rounded-2xl border border-border/80 bg-card p-5 shadow-card sm:p-6"
          >
            <div className="flex items-start justify-between gap-3">
              <Skeleton className="size-11 rounded-xl" />
              <div className="flex gap-1">
                <Skeleton className="size-9 rounded-lg" />
                <Skeleton className="size-9 rounded-lg" />
              </div>
            </div>
            <div className="mt-5 space-y-2.5">
              <Skeleton className="h-5 w-2/3" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-4/5" />
            </div>
            <div className="mt-6 flex items-center justify-between gap-3 border-t border-border/70 pt-4">
              <Skeleton className="h-8 w-32 rounded-lg" />
              <Skeleton className="h-3 w-10" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
