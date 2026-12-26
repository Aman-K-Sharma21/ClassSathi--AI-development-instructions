import type { ChatMessageItem } from '../types';
import { SourceReferenceList } from './SourceReferenceList';
import styles from '../tutor.module.css';

export interface ChatMessageProps {
  message: ChatMessageItem;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
}

export function ChatMessage({ message }: ChatMessageProps) {
  const isUser = message.role === 'user';

  return (
    <div
      className={[
        styles.messageRow,
        isUser ? styles.messageRowUser : styles.messageRowAssistant,
      ].join(' ')}
    >
      <div
        className={[
          styles.bubble,
          isUser ? styles.bubbleUser : styles.bubbleAssistant,
        ].join(' ')}
      >
        {message.content}
      </div>
      {!isUser && <SourceReferenceList citations={message.citations} />}
      <span className={styles.messageMeta}>
        {isUser ? 'You' : 'ClassSathi Tutor'} · {formatTime(message.created_at)}
      </span>
    </div>
  );
}
