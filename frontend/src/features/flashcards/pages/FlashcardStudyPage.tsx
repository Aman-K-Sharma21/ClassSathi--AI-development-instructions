import { useCallback, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { useFlashcardListQuery, useSubmitReviewMutation } from '../hooks/useFlashcards';
import { FLASHCARD_RATINGS, getFlashcardReviewError } from '../lib/flashcards';
import type { FlashcardReviewRating } from '../types';

export function FlashcardStudyPage() {
  const navigate = useNavigate();
  const [currentIndex, setCurrentIndex] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);
  // Keep the due reference time fixed for this mount so re-renders do not
  // change the TanStack Query key and cause an endless refetch loop.
  const [dueBefore] = useState(() => new Date().toISOString());
  const reviewInFlightRef = useRef(false);

  const listQuery = useFlashcardListQuery({
    dueBefore,
    limit: 20,
    offset: 0,
  });
  const submitMutation = useSubmitReviewMutation();

  const cards = listQuery.data?.items ?? [];
  const card = cards[currentIndex];

  const handleReveal = useCallback(() => {
    setRevealed(true);
    if (!idempotencyKey) {
      setIdempotencyKey(crypto.randomUUID());
    }
  }, [idempotencyKey]);

  const handleRate = useCallback(
    (rating: FlashcardReviewRating) => {
      if (!card || !idempotencyKey || reviewInFlightRef.current) return;
      reviewInFlightRef.current = true;
      submitMutation.mutate(
        { flashcardId: card.id, rating, idempotencyKey },
        {
          onSuccess: () => {
            reviewInFlightRef.current = false;
            setRevealed(false);
            setIdempotencyKey(null);
            setCurrentIndex((i) => i + 1);
          },
          onError: () => {
            reviewInFlightRef.current = false;
          },
        },
      );
    },
    [card, idempotencyKey, submitMutation],
  );

  if (listQuery.isLoading) {
    return <p className="text-sm text-muted-foreground">Loading cards…</p>;
  }

  if (listQuery.isError) {
    return (
      <p className="text-sm text-destructive">
        Could not load study cards.
      </p>
    );
  }

  if (!card) {
    return (
      <div className="space-y-4">
        <PageHeader title="Study" description="No cards due right now." />
        <Button onClick={() => navigate('/flashcards')}>Back to library</Button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Study"
        description={`Card ${currentIndex + 1} of ${cards.length}`}
      />

      <Card className="mx-auto max-w-xl p-6">
        <p className="text-lg font-medium">{card.front}</p>
        {revealed ? (
          <div className="mt-4 border-t pt-4">
            <p className="text-base">{card.back}</p>
            <div className="mt-4 flex flex-wrap gap-2">
              {FLASHCARD_RATINGS.map((rating) => (
                <Button
                  key={rating}
                  disabled={submitMutation.isPending}
                  onClick={() => handleRate(rating)}
                >
                  {rating}
                </Button>
              ))}
            </div>
            {submitMutation.isError ? (
              <p className="mt-2 text-sm text-destructive">
                {getFlashcardReviewError(submitMutation.error)}
              </p>
            ) : null}
          </div>
        ) : (
          <div className="mt-4">
            <Button onClick={handleReveal}>Reveal answer</Button>
          </div>
        )}
      </Card>
    </div>
  );
}