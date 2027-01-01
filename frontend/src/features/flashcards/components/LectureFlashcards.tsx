import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { useFlashcardListQuery, useGenerateFlashcardsMutation } from '../hooks/useFlashcards';
import { FLASHCARD_PAGE_SIZE } from '../lib/flashcards';
import { getFlashcardGenerationError } from '../lib/flashcards';
import type { Lecture } from '@/features/lectures/types';

interface LectureFlashcardsProps {
  lecture: Lecture;
}

export function LectureFlashcards({ lecture }: LectureFlashcardsProps) {
  const [count, setCount] = useState(10);
  const [generated, setGenerated] = useState(false);

  const listQuery = useFlashcardListQuery({
    lectureId: lecture.id,
    limit: FLASHCARD_PAGE_SIZE,
    offset: 0,
  });
  const generateMutation = useGenerateFlashcardsMutation();

  const cards = listQuery.data?.items ?? [];

  async function handleGenerate() {
    try {
      await generateMutation.mutateAsync({ lectureId: lecture.id, count });
      setGenerated(true);
      await listQuery.refetch();
    } catch {
      // Error surfaced via mutation state.
    }
  }

  return (
    <Card className="space-y-4 p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">Flashcards</h2>
        <Link to={`/flashcards?lectureId=${lecture.id}`}>
          <Button variant="outline" size="sm">
            Open library
          </Button>
        </Link>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <label className="text-sm" htmlFor="flashcard-count">
          Count
        </label>
        <select
          id="flashcard-count"
          className="rounded-md border px-2 py-1 text-sm"
          value={count}
          onChange={(event) => setCount(Number(event.target.value))}
          disabled={generateMutation.isPending}
        >
          {Array.from({ length: 20 }, (_, i) => i + 1).map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
        <Button
          size="sm"
          onClick={handleGenerate}
          disabled={generateMutation.isPending || lecture.processing_status !== 'ready'}
        >
          {generateMutation.isPending ? 'Generating…' : 'Generate flashcards'}
        </Button>
      </div>

      {lecture.processing_status !== 'ready' ? (
        <p className="text-sm text-muted-foreground">
          The lecture transcript must be ready before generating flashcards.
        </p>
      ) : null}

      {generateMutation.isError ? (
        <p className="text-sm text-destructive">
          {getFlashcardGenerationError(generateMutation.error)}
        </p>
      ) : null}

      {generated && !generateMutation.isError ? (
        <p className="text-sm text-green-600">
          Flashcards generated successfully.
        </p>
      ) : null}

      {listQuery.isLoading ? (
        <p className="text-sm text-muted-foreground">Loading flashcards…</p>
      ) : cards.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No flashcards generated yet.
        </p>
      ) : (
        <ul className="space-y-2">
          {cards.map((card) => (
            <li key={card.id} className="rounded-md border p-2 text-sm">
              {card.front}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}