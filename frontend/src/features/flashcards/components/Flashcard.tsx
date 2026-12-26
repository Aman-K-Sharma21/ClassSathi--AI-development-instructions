import type { KeyboardEvent } from 'react';
import type { FlashcardItem } from '../types';
import styles from '../flashcards.module.css';

export interface FlashcardProps {
  card: FlashcardItem;
  isFlipped: boolean;
  onToggleFlip: () => void;
}

export function Flashcard({ card, isFlipped, onToggleFlip }: FlashcardProps) {
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onToggleFlip();
    }
  };

  return (
    <div className={styles.perspective}>
      <div
        role="button"
        tabIndex={0}
        aria-pressed={isFlipped}
        aria-label={isFlipped ? 'Flashcard answer side. Press to flip to question.' : 'Flashcard question side. Press to reveal answer.'}
        className={[styles.cardInner, isFlipped ? styles.cardFlipped : '']
          .filter(Boolean)
          .join(' ')}
        onClick={onToggleFlip}
        onKeyDown={handleKeyDown}
      >
        <div className={`${styles.face} ${styles.faceFront}`}>
          <span className={styles.faceLabel}>Question</span>
          <p className={styles.faceContent}>{card.front}</p>
          <span className={styles.faceHint}>Click or press Space to reveal answer</span>
        </div>

        <div className={`${styles.face} ${styles.faceBack}`}>
          <span className={styles.faceLabel}>Answer</span>
          <p className={styles.faceContent}>{card.back}</p>
          <span className={styles.faceHint}>Click or press Space to flip back</span>
        </div>
      </div>
    </div>
  );
}
