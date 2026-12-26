import { useCallback, useEffect, useState } from 'react';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { Flashcard } from '../components/Flashcard';
import { flashcardService } from '../services/flashcardService';
import type { FlashcardItem, FlashcardRating } from '../types';
import styles from '../flashcards.module.css';

const RATINGS: { value: FlashcardRating; label: string }[] = [
  { value: 'again', label: 'Again' },
  { value: 'hard', label: 'Hard' },
  { value: 'good', label: 'Good' },
  { value: 'easy', label: 'Easy' },
];

export function FlashcardsPage() {
  const [cards, setCards] = useState<FlashcardItem[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [isFlipped, setIsFlipped] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [isReviewing, setIsReviewing] = useState(false);
  const [reviewNotice, setReviewNotice] = useState<string | null>(null);

  const fetchCards = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await flashcardService.listDue({ limit: 50, offset: 0 });
      setCards(data.items);
      setCurrentIndex(0);
      setIsFlipped(false);
    } catch (err) {
      setLoadError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load flashcards.' }),
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchCards();
  }, [fetchCards]);

  const activeCard = cards[currentIndex] ?? null;

  const goToIndex = (nextIdx: number) => {
    setIsFlipped(false);
    setReviewNotice(null);
    setCurrentIndex(nextIdx);
  };

  const handleRate = async (rating: FlashcardRating) => {
    if (!activeCard) return;
    setIsReviewing(true);
    setReviewNotice(null);
    try {
      const res = await flashcardService.submitReview(activeCard.id, rating);
      setReviewNotice(
        env.useMockData
          ? `Demo review recorded ("${rating}") — not saved to backend.`
          : `Review saved ("${rating}"). Next due in ${res.interval_days} day(s).`,
      );
      if (currentIndex < cards.length - 1) {
        setIsFlipped(false);
        setCurrentIndex((i) => i + 1);
      }
    } catch (err) {
      setReviewNotice(
        err instanceof ApiError ? err.message : 'Unable to submit review.',
      );
    } finally {
      setIsReviewing(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="Flashcards"
        description="Flip cards to recall concepts and submit reviews to update server-managed due dates."
        actions={env.useMockData ? <span className="demo-badge">Mock Flashcards</span> : undefined}
      />

      {isLoading ? (
        <Card>
          <LoadingState message="Loading due flashcards…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not load flashcards"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={() => void fetchCards()}
          />
        </Card>
      ) : !activeCard ? (
        <Card>
          <EmptyState
            title="No due flashcards"
            message="You are all caught up. Generate more flashcards from a ready lecture when needed."
          />
        </Card>
      ) : (
        <div className={styles.stage}>
          <div className={styles.counter}>
            Card {currentIndex + 1} of {cards.length}
          </div>

          <Flashcard
            card={activeCard}
            isFlipped={isFlipped}
            onToggleFlip={() => setIsFlipped((f) => !f)}
          />

          {reviewNotice && (
            <div className="cs-alert cs-alert--success" role="status">
              {reviewNotice}
            </div>
          )}

          {isFlipped && (
            <Card title="How well did you remember this?">
              <div className={styles.ratingsRow}>
                {RATINGS.map((r) => (
                  <Button
                    key={r.value}
                    variant={r.value === 'again' ? 'danger' : r.value === 'good' ? 'primary' : 'secondary'}
                    isLoading={isReviewing}
                    onClick={() => void handleRate(r.value)}
                  >
                    {r.label}
                  </Button>
                ))}
              </div>
            </Card>
          )}

          <div className={styles.controlsRow}>
            <Button
              variant="secondary"
              disabled={currentIndex === 0}
              onClick={() => goToIndex(Math.max(0, currentIndex - 1))}
            >
              ← Previous
            </Button>
            <Button variant="ghost" onClick={() => setIsFlipped((f) => !f)}>
              {isFlipped ? 'Show question' : 'Reveal answer'}
            </Button>
            <Button
              variant="secondary"
              disabled={currentIndex >= cards.length - 1}
              onClick={() => goToIndex(Math.min(cards.length - 1, currentIndex + 1))}
            >
              Next →
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
