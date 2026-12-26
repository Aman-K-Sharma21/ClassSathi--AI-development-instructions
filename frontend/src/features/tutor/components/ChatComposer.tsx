import { useState, type FormEvent, type KeyboardEvent } from 'react';
import { Button } from '../../../components/shared';
import styles from '../tutor.module.css';

export interface ChatComposerProps {
  isSending: boolean;
  disabled?: boolean;
  onSend: (content: string) => Promise<void> | void;
}

export function ChatComposer({
  isSending,
  disabled = false,
  onSend,
}: ChatComposerProps) {
  const [text, setText] = useState('');

  const submit = async () => {
    const trimmed = text.trim();
    if (!trimmed || isSending || disabled) return;
    setText('');
    await onSend(trimmed);
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void submit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void submit();
    }
  };

  return (
    <form className={styles.composer} onSubmit={handleSubmit}>
      <label htmlFor="tutor-composer-input" className="sr-only">
        Ask the AI tutor a question
      </label>
      <textarea
        id="tutor-composer-input"
        className={styles.composerInput}
        placeholder="Ask a question about this subject's lectures… (Enter to send)"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={handleKeyDown}
        disabled={disabled || isSending}
        rows={1}
      />
      <Button type="submit" isLoading={isSending} disabled={disabled || !text.trim()}>
        Send
      </Button>
    </form>
  );
}
