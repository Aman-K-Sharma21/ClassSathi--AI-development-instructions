import { Skeleton } from '@/components/ui/skeleton';

export function LectureListSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading lectures"
      className="space-y-5"
    >
      <span className="sr-only">Loading lectures…</span>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }).map((_, index) => (
          <div
            key={index}
            className="rounded-2xl border border-border/80 bg-card p-5 pl-6 shadow-card sm:p-6 sm:pl-7"
          >
            <div className="flex items-start justify-between gap-3">
              <Skeleton className="h-7 w-28 rounded-full" />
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
            <div className="mt-6 space-y-3 border-t border-border/70 pt-4">
              <Skeleton className="h-3 w-36" />
              <div className="flex items-center justify-between gap-3">
                <Skeleton className="h-8 w-32 rounded-lg" />
                <Skeleton className="h-3 w-20" />
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
