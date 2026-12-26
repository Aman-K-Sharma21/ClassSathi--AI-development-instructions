import styles from '../quizzes.module.css';

export interface AnswerOptionProps {
  label: string;
  optionKey: string;
  isSelected: boolean;
  onSelect: () => void;
}

export function AnswerOption({
  label,
  optionKey,
  isSelected,
  onSelect,
}: AnswerOptionProps) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={isSelected}
      className={[styles.optionBtn, isSelected ? styles.optionSelected : '']
        .filter(Boolean)
        .join(' ')}
      onClick={onSelect}
    >
      <span className={styles.optionKey} aria-hidden="true">
        {optionKey}
      </span>
      <span>{label}</span>
    </button>
  );
}
