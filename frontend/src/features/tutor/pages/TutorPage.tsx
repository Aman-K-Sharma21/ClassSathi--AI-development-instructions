import { useCallback, useEffect, useState, type FormEvent } from 'react';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Input,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { ApiError } from '../../../services/apiClient';
import { ChatComposer } from '../components/ChatComposer';
import { ChatWindow } from '../components/ChatWindow';
import { tutorService } from '../services/tutorService';
import type { ChatMessageItem, ChatSession } from '../types';
import styles from '../tutor.module.css';

const DEFAULT_MOCK_SUBJECT_ID = '61aa0d7d-2f17-40fb-a52b-07aaf7a68cf3';

export function TutorPage() {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);

  const [isLoadingSessions, setIsLoadingSessions] = useState(true);
  const [sessionsError, setSessionsError] = useState<ApiError | null>(null);
  const [isLoadingMessages, setIsLoadingMessages] = useState(false);
  const [messagesError, setMessagesError] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  const [isCreating, setIsCreating] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newSubjectId, setNewSubjectId] = useState(
    env.useMockData ? DEFAULT_MOCK_SUBJECT_ID : '',
  );

  const fetchSessions = useCallback(async () => {
    setIsLoadingSessions(true);
    setSessionsError(null);
    try {
      const data = await tutorService.listSessions({ limit: 20, offset: 0 });
      setSessions(data.items);
      setSelectedSessionId((prev) => prev ?? data.items[0]?.id ?? null);
    } catch (err) {
      setSessionsError(
        err instanceof ApiError
          ? err
          : new ApiError(0, { code: 'request_failed', message: 'Unable to load chat sessions.' }),
      );
    } finally {
      setIsLoadingSessions(false);
    }
  }, []);

  const fetchMessages = useCallback(async (sessionId: string) => {
    setIsLoadingMessages(true);
    setMessagesError(null);
    try {
      const data = await tutorService.listMessages(sessionId, { limit: 50, offset: 0 });
      setMessages(data.items);
    } catch (err) {
      setMessagesError(
        err instanceof ApiError ? err.message : 'Unable to load messages.',
      );
    } finally {
      setIsLoadingMessages(false);
    }
  }, []);

  useEffect(() => {
    void fetchSessions();
  }, [fetchSessions]);

  useEffect(() => {
    if (selectedSessionId) {
      void fetchMessages(selectedSessionId);
    } else {
      setMessages([]);
    }
  }, [selectedSessionId, fetchMessages]);

  const handleCreateSession = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!newTitle.trim() || !newSubjectId.trim()) return;
    try {
      const created = await tutorService.createSession({
        title: newTitle.trim(),
        subject_id: newSubjectId.trim(),
      });
      setSessions((prev) => [created, ...prev]);
      setSelectedSessionId(created.id);
      setNewTitle('');
      setIsCreating(false);
    } catch (err) {
      setSendError(err instanceof ApiError ? err.message : 'Unable to create session.');
    }
  };

  const handleSend = async (content: string) => {
    if (!selectedSessionId) return;
    setIsSending(true);
    setSendError(null);
    try {
      const res = await tutorService.sendMessage(selectedSessionId, { content });
      setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
    } catch (err) {
      setSendError(
        err instanceof ApiError ? err.message : 'Unable to send message right now.',
      );
    } finally {
      setIsSending(false);
    }
  };

  const activeSession = sessions.find((s) => s.id === selectedSessionId) ?? null;

  return (
    <div>
      <PageHeader
        title="AI Tutor"
        description="Ask contextual questions scoped to one subject and inspect returned lecture citations."
        actions={
          <>
            {env.useMockData && <span className="demo-badge">Mock Tutor</span>}
            <Button onClick={() => setIsCreating((v) => !v)}>
              {isCreating ? 'Close form' : '+ New chat'}
            </Button>
          </>
        }
      />

      {isCreating && (
        <Card title="Start a new tutor session" style={{ marginBottom: '1.25rem' }}>
          <form
            onSubmit={handleCreateSession}
            style={{ display: 'flex', flexWrap: 'wrap', gap: '1rem', alignItems: 'flex-end' }}
          >
            <div style={{ flex: '1 1 220px' }}>
              <Input
                label="Session title"
                placeholder="e.g., Mitosis review"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                required
              />
            </div>
            <div style={{ flex: '1 1 260px' }}>
              <Input
                label="Subject ID (UUID)"
                placeholder="Subject UUID"
                value={newSubjectId}
                onChange={(e) => setNewSubjectId(e.target.value)}
                required
              />
            </div>
            <Button type="submit">Create session</Button>
          </form>
        </Card>
      )}

      {isLoadingSessions ? (
        <Card>
          <LoadingState message="Loading tutor sessions…" />
        </Card>
      ) : sessionsError ? (
        <Card>
          <ErrorState
            title="Could not load tutor sessions"
            message={sessionsError.message}
            requestId={sessionsError.requestId}
            onRetry={() => void fetchSessions()}
          />
        </Card>
      ) : (
        <div className={styles.tutorLayout}>
          <Card padded={false} className={styles.sessionsPanel}>
            <div className="cs-nav__label" style={{ padding: '0 0.25rem' }}>
              Sessions ({sessions.length})
            </div>
            {sessions.length === 0 ? (
              <EmptyState
                title="No chats yet"
                message="Start a chat session scoped to a subject."
              />
            ) : (
              <ul className={styles.sessionsList}>
                {sessions.map((s) => (
                  <li key={s.id}>
                    <button
                      type="button"
                      className={[
                        styles.sessionItem,
                        s.id === selectedSessionId ? styles.sessionItemActive : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                      onClick={() => setSelectedSessionId(s.id)}
                    >
                      <span className={styles.sessionTitle}>{s.title}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card padded={false} className={styles.chatPanel}>
            <div className={styles.chatHeader}>
              <h2 className={styles.chatHeaderTitle}>
                {activeSession ? activeSession.title : 'Select a session'}
              </h2>
              {env.useMockData && <span className="demo-badge">Demo Responses</span>}
            </div>

            {sendError && (
              <div className="cs-alert cs-alert--error" role="alert" style={{ margin: '0.75rem 1rem 0' }}>
                {sendError}
              </div>
            )}

            <ChatWindow
              messages={messages}
              isLoading={isLoadingMessages}
              isSending={isSending}
              error={messagesError}
              onRetry={() =>
                selectedSessionId ? void fetchMessages(selectedSessionId) : undefined
              }
            />

            <ChatComposer
              isSending={isSending}
              disabled={!activeSession}
              onSend={handleSend}
            />
          </Card>
        </div>
      )}
    </div>
  );
}
