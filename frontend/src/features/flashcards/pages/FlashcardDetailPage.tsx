import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { useFlashcardDetailQuery } from '../hooks/useFlashcards';
import { useFlashcardReviewsQuery } from '../hooks/useFlashcards';
import { FLASHCARD_PAGE_SIZE } from '../lib/flashcards';

export function FlashcardDetailPage() {
  const { flashcardId } = useParams();
  const [offset, setOffset] = useState(0);

  const detailQuery = useFlashcardDetailQuery(flashcardId ?? '');
  const reviewsQuery = useFlashcardReviewsQuery(flashcardId ?? '', {
    limit: FLASHCARD_PAGE_SIZE,
    offset,
  });

  if (!flashcardId) return null;

  const card = detailQuery.data;
  const reviews = reviewsQuery.data?.items ?? [];
  const pagination = reviewsQuery.data?.pagination;

  return (
    <div className="space-y-6">
      <PageHeader title="Flashcard" description="Review history and scheduling." />

      {detailQuery.isLoading ? (
        <p className="text-sm text-muted-foreground">Loading card…</p>
      ) : detailQuery.isError || !card ? (
        <p className="text-sm text-destructive">Could not load this flashcard.</p>
      ) : (
        <Card className="p-4">
          <p className="font-medium">{card.front}</p>
          <p className="mt-2 text-sm text-muted-foreground">{card.back}</p>
          <p className="mt-2 text-xs text-muted-foreground">
            Due {new Date(card.due_at).toLocaleString()}
          </p>
        </Card>
      )}

      <div className="space-y-3">
        <h2 className="text-lg font-semibold">Review history</h2>
        {reviewsQuery.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading history…</p>
        ) : reviews.length === 0 ? (
          <p className="text-sm text-muted-foreground">No reviews yet.</p>
        ) : (
          <div className="space-y-2">
            {reviews.map((review, index) => (
              <Card key={index} className="p-3 text-sm">
                <span className="font-medium">{review.rating}</span>
                <span className="ml-2 text-muted-foreground">
                  {new Date(review.reviewed_at).toLocaleString()}
                </span>
                <span className="ml-2 text-muted-foreground">
                  Next due {new Date(review.due_at_after).toLocaleString()}
                </span>
              </Card>
            ))}
          </div>
        )}

        {pagination && pagination.total > FLASHCARD_PAGE_SIZE ? (
          <div className="flex justify-between">
            <Button
              variant="outline"
              disabled={offset === 0}
              onClick={() => setOffset((v) => Math.max(0, v - FLASHCARD_PAGE_SIZE))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              disabled={offset + FLASHCARD_PAGE_SIZE >= pagination.total}
              onClick={() => setOffset((v) => v + FLASHCARD_PAGE_SIZE)}
            >
              Next
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}