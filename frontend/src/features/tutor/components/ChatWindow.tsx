import { useEffect, useRef } from 'react';
import { EmptyState, ErrorState, LoadingState } from '../../../components/shared';
import type { ChatMessageItem } from '../types';
import { ChatMessage } from './ChatMessage';
import styles from '../tutor.module.css';

export interface ChatWindowProps {
  messages: ChatMessageItem[];
  isLoading: boolean;
  isSending: boolean;
  error: string | null;
  onRetry?: () => void;
}

export function ChatWindow({
  messages,
  isLoading,
  isSending,
  error,
  onRetry,
}: ChatWindowProps) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, isSending]);

  return (
    <div className={styles.messagesArea} aria-live="polite">
      {isLoading ? (
        <LoadingState message="Loading conversation…" />
      ) : error ? (
        <ErrorState
          title="Could not load messages"
          message={error}
          onRetry={onRetry}
        />
      ) : messages.length === 0 ? (
        <EmptyState
          title="Ask your first question"
          message="Questions are grounded in the selected subject's indexed lecture notes and transcripts."
        />
      ) : (
        messages.map((msg) => <ChatMessage key={msg.id} message={msg} />)
      )}

      {isSending && (
        <div className={`${styles.messageRow} ${styles.messageRowAssistant}`}>
          <div className={`${styles.bubble} ${styles.bubbleAssistant}`}>
            Thinking…
          </div>
        </div>
      )}
      <div ref={bottomRef} />
    </div>
  );
}
