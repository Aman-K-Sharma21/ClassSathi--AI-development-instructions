import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { PageHeader } from '@/components/shared/PageHeader';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useLecturesQuery } from '@/features/lectures/hooks/useLectures';
import { useGenerateQuizMutation } from '../hooks/useQuizzes';
import { getQuizGenerationError } from '../lib/quizzes';

export function QuizGeneratePage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const initialLectureId = searchParams.get('lectureId') ?? '';

  const [subjectId, setSubjectId] = useState('');
  const [lectureId, setLectureId] = useState(initialLectureId);
  const [title, setTitle] = useState('');
  const [questionCount, setQuestionCount] = useState(5);
  const [difficulty, setDifficulty] = useState<'easy' | 'medium' | 'hard' | 'mixed'>(
    'mixed',
  );
  const [submitting, setSubmitting] = useState(false);

  const subjectsQuery = useSubjectsQuery({ limit: 100, offset: 0 });
  const lecturesQuery = useLecturesQuery(subjectId, { limit: 100, offset: 0 });
  const generateMutation = useGenerateQuizMutation();

  const readyLectures = (lecturesQuery.data?.items ?? []).filter(
    (lecture) => lecture.processing_status === 'ready',
  );

  useEffect(() => {
    if (initialLectureId && !subjectId) {
      // Keep the selected lecture visible even before a subject is chosen.
      setLectureId(initialLectureId);
    }
  }, [initialLectureId, subjectId]);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || generateMutation.isPending || !lectureId || !title.trim()) {
      return;
    }

    setSubmitting(true);
    generateMutation.mutate(
      {
        lectureId,
        input: {
          title: title.trim(),
          question_count: questionCount,
          difficulty,
          question_types: ['multiple_choice'],
        },
      },
      {
        onSuccess: (quiz) => {
          setSubmitting(false);
          navigate(`/quizzes/${quiz.id}`);
        },
        onError: () => {
          setSubmitting(false);
        },
      },
    );
  }

  return (
    <div className="animate-rise-in space-y-6">
      <PageHeader
        eyebrow="Quiz generation"
        title="Generate quiz"
        description="Create a multiple-choice quiz from a ready lecture transcript."
      />

      <Card>
        <CardContent className="p-5">
          <form className="space-y-5" onSubmit={handleSubmit}>
            {!initialLectureId ? (
              <>
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground" htmlFor="quiz-subject">
                    Subject
                  </label>
                  <select
                    id="quiz-subject"
                    className="h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    value={subjectId}
                    onChange={(event) => {
                      setSubjectId(event.target.value);
                      setLectureId('');
                    }}
                    disabled={subjectsQuery.isPending}
                  >
                    <option value="">Select a subject</option>
                    {subjectsQuery.data?.items.map((subject) => (
                      <option key={subject.id} value={subject.id}>
                        {subject.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground" htmlFor="quiz-lecture">
                    Lecture
                  </label>
                  <select
                    id="quiz-lecture"
                    className="h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                    value={lectureId}
                    onChange={(event) => setLectureId(event.target.value)}
                    disabled={!subjectId || lecturesQuery.isPending}
                  >
                    <option value="">Select a ready lecture</option>
                    {readyLectures.map((lecture) => (
                      <option key={lecture.id} value={lecture.id}>
                        {lecture.title}
                      </option>
                    ))}
                  </select>
                  {subjectId && readyLectures.length === 0 ? (
                    <p className="text-xs text-muted-foreground">
                      No ready lectures are available for this subject.
                    </p>
                  ) : null}
                </div>
              </>
            ) : (
              <p className="text-sm text-muted-foreground">
                Generating a quiz from the selected lecture.
              </p>
            )}

            <div className="space-y-2">
              <label className="text-sm font-medium text-foreground" htmlFor="quiz-title">
                Title
              </label>
              <Input
                id="quiz-title"
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                maxLength={200}
                disabled={generateMutation.isPending}
                required
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <label className="text-sm font-medium text-foreground" htmlFor="quiz-count">
                  Number of questions
                </label>
                <Input
                  id="quiz-count"
                  type="number"
                  min={1}
                  max={20}
                  value={questionCount}
                  onChange={(event) =>
                    setQuestionCount(Number(event.target.value))
                  }
                  disabled={generateMutation.isPending}
                />
              </div>

              <div className="space-y-2">
                <label className="text-sm font-medium text-foreground" htmlFor="quiz-difficulty">
                  Difficulty
                </label>
                <select
                  id="quiz-difficulty"
                  className="h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                  value={difficulty}
                  onChange={(event) =>
                    setDifficulty(
                      event.target.value as 'easy' | 'medium' | 'hard' | 'mixed',
                    )
                  }
                  disabled={generateMutation.isPending}
                >
                  <option value="easy">Easy</option>
                  <option value="medium">Medium</option>
                  <option value="hard">Hard</option>
                  <option value="mixed">Mixed</option>
                </select>
              </div>
            </div>

            <div className="space-y-2">
              <label className="text-sm font-medium text-foreground" htmlFor="quiz-types">
                Question types
              </label>
              <select
                id="quiz-types"
                className="h-10 w-full rounded-lg border border-input bg-card px-3 text-sm"
                value="multiple_choice"
                disabled
              >
                <option value="multiple_choice">Multiple choice</option>
              </select>
              <p className="text-xs text-muted-foreground">
                The backend currently supports multiple-choice questions.
              </p>
            </div>

            {generateMutation.isError ? (
              <FormAlert tone="error">
                <p>{getQuizGenerationError(generateMutation.error).message}</p>
              </FormAlert>
            ) : null}

            <div className="flex flex-wrap gap-3">
              <Button
                type="submit"
                disabled={
                  generateMutation.isPending ||
                  submitting ||
                  !lectureId ||
                  !title.trim()
                }
              >
                {generateMutation.isPending || submitting
                  ? 'Generating…'
                  : 'Generate quiz'}
              </Button>
              <Button asChild variant="outline">
                <Link to="/quizzes">Cancel</Link>
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {subjectsQuery.isPending ? (
        <div role="status" aria-label="Loading subjects">
          <Skeleton className="h-24 rounded-2xl" />
        </div>
      ) : null}
    </div>
  );
}