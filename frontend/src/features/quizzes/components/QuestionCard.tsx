import { Card } from '../../../components/shared';
import type { QuizQuestion } from '../types';
import { AnswerOption } from './AnswerOption';
import styles from '../quizzes.module.css';

const OPTION_KEYS = ['A', 'B', 'C', 'D', 'E', 'F'];

export interface QuestionCardProps {
  question: QuizQuestion;
  questionNumber: number;
  selectedAnswer: string | undefined;
  onSelectAnswer: (answer: string) => void;
}

export function QuestionCard({
  question,
  questionNumber,
  selectedAnswer,
  onSelectAnswer,
}: QuestionCardProps) {
  return (
    <Card title={`Question ${questionNumber}`}>
      <p className={styles.questionPrompt}>{question.prompt}</p>
      <div
        className={styles.optionsList}
        role="radiogroup"
        aria-label={`Options for question ${questionNumber}`}
      >
        {question.options.map((opt, idx) => (
          <AnswerOption
            key={opt}
            optionKey={OPTION_KEYS[idx] ?? String(idx + 1)}
            label={opt}
            isSelected={selectedAnswer === opt}
            onSelect={() => onSelectAnswer(opt)}
          />
        ))}
      </div>
    </Card>
  );
}
