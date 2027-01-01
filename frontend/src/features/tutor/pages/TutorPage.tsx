import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { PageHeader } from '@/components/shared/PageHeader';
import { Skeleton } from '@/components/ui/skeleton';
import { FormAlert } from '@/features/auth/components/FormAlert';
import { useSubjectsQuery } from '@/features/subjects/hooks/useSubjects';
import { useLecturesQuery } from '@/features/lectures/hooks/useLectures';
import { useLectureQuery } from '@/features/lectures/hooks/useLectures';
import { useLectureTranscriptQuery } from '@/features/lectures/hooks/useLectureTranscript';
import { findMatchingTranscriptSegmentIndex, formatTranscriptSegmentTime } from '@/features/lectures/lib/transcript';
import {
  useCreateTutorConversationMutation,
  useSubmitTutorMessageMutation,
  useTutorConversationQuery,
  useTutorConversationsQuery,
  useTutorMessagesQuery,
} from '../hooks/useTutor';
import { TUTOR_PAGE_SIZE, TUTOR_MESSAGE_MAX_LENGTH, getTutorErrorMessage, hasRelevantContextLabel } from '../lib/tutor';
import type { TutorSourceRef } from '../types';

const SUBJECT_LIMIT = 100;
const LECTURE_LIMIT = 100;

export function TutorPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [subjectId, setSubjectId] = useState('');
  const [lectureId, setLectureId] = useState(searchParams.get('lectureId') ?? '');
  const [conversationId, setConversationId] = useState(searchParams.get('conversationId') ?? '');
  const [question, setQuestion] = useState('');
  const [showHistory, setShowHistory] = useState(false);
  const [contextByMessage, setContextByMessage] = useState<Record<string, boolean>>({});
  const createGuardRef = useRef(false);

  const subjectsQuery = useSubjectsQuery({ limit: SUBJECT_LIMIT, offset: 0 });
  const lecturesQuery = useLecturesQuery(subjectId, { limit: LECTURE_LIMIT, offset: 0 });
  const activeConversationQuery = useTutorConversationQuery(conversationId);
  const activeLectureId = lectureId || activeConversationQuery.data?.lecture_id || '';
  const activeLectureQuery = useLectureQuery(activeLectureId);
  const transcriptQuery = useLectureTranscriptQuery({
    lectureId: activeLectureId,
    enabled: Boolean(activeLectureId),
  });

  const conversationsQuery = useTutorConversationsQuery({
    lectureId: activeLectureId || undefined,
    limit: TUTOR_PAGE_SIZE,
    offset: 0,
  });
  const messagesQuery = useTutorMessagesQuery(conversationId, {
    limit: TUTOR_PAGE_SIZE,
    offset: 0,
  }, Boolean(conversationId));

  const createMutation = useCreateTutorConversationMutation();
  const submitMutation = useSubmitTutorMessageMutation();

  const subjects = subjectsQuery.data?.items ?? [];
  const lectures = lecturesQuery.data?.items ?? [];
  const conversations = conversationsQuery.data?.items ?? [];
  const messages = messagesQuery.data?.items ?? [];

  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    if (lectureId) next.set('lectureId', lectureId); else next.delete('lectureId');
    if (conversationId) next.set('conversationId', conversationId); else next.delete('conversationId');
    setSearchParams(next, { replace: true });
  }, [lectureId, conversationId, searchParams, setSearchParams]);

  useEffect(() => {
    if (activeConversationQuery.data?.lecture_id && !lectureId) {
      setLectureId(activeConversationQuery.data.lecture_id);
    }
  }, [activeConversationQuery.data, lectureId]);

  useEffect(() => {
    if (activeLectureQuery.data?.subject_id && !subjectId) {
      setSubjectId(activeLectureQuery.data.subject_id);
    }
  }, [activeLectureQuery.data?.subject_id, subjectId]);

  async function handleCreateConversation() {
    if (!activeLectureId || createGuardRef.current || createMutation.isPending) return;
    createGuardRef.current = true;
    try {
      const conversation = await createMutation.mutateAsync({
        lectureId: activeLectureId,
        title: null,
      });
      setConversationId(conversation.id);
    } finally {
      createGuardRef.current = false;
    }
  }

  async function handleSend() {
    const trimmed = question.trim();
    if (!trimmed || !conversationId || submitMutation.isPending) return;
    if (trimmed.length > TUTOR_MESSAGE_MAX_LENGTH) return;
    try {
      const result = await submitMutation.mutateAsync({
        conversationId,
        question: trimmed,
      });
      setContextByMessage((previous) => ({
        ...previous,
        [result.assistant_message.id]: result.has_relevant_context,
      }));
      setQuestion('');
    } catch {
      // Keep typed question for retry.
    }
  }

  function renderSourceRefs(refs: TutorSourceRef[]) {
    if (!refs.length) return null;
    return (
      <ul className="mt-2 flex flex-wrap gap-2">
        {refs.map((ref, index) => {
          const sourceRef = ref.source_refs?.[0];
          const start = sourceRef?.start_seconds ?? ref.start_seconds;
          const end = sourceRef?.end_seconds ?? ref.end_seconds;
          const source =
            typeof start === 'number' &&
            Number.isFinite(start) &&
            typeof end === 'number' &&
            Number.isFinite(end) &&
            end > start
              ? { start_seconds: start, end_seconds: end }
              : null;
          const matches =
            source !== null &&
            transcriptQuery.data !== undefined &&
            transcriptQuery.data !== null &&
            findMatchingTranscriptSegmentIndex(
              transcriptQuery.data.segments,
              source,
            ) >= 0;
          const canNavigate =
            matches && Boolean(activeLectureId) && source !== null;

          return (
            <li key={index}>
              {source ? (
                canNavigate ? (
                  <button
                    type="button"
                    onClick={() => {
                      if (!activeLectureId || !source) return;
                      const params = new URLSearchParams({
                        transcriptStart: String(source.start_seconds),
                        transcriptEnd: String(source.end_seconds),
                        focus: String(Date.now()),
                      });
                      navigate(
                        `/lectures/${encodeURIComponent(activeLectureId)}?${params.toString()}`,
                      );
                    }}
                    className="inline-flex items-center gap-2 rounded-lg border border-primary/25 bg-primary/[0.06] px-3 py-2 text-xs font-medium text-foreground outline-none transition-colors hover:bg-primary/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background"
                  >
                    <span className="tabular-nums">
                      {formatTranscriptSegmentTime(source)}
                    </span>
                    <span className="text-muted-foreground">
                      View in transcript
                    </span>
                  </button>
                ) : (
                  <span className="inline-flex items-center gap-2 rounded-lg border border-border/70 bg-card px-3 py-2 text-xs text-muted-foreground">
                    <span className="tabular-nums">
                      {formatTranscriptSegmentTime(source)}
                    </span>
                    {matches
                      ? 'View in transcript'
                      : 'No matching transcript segment'}
                  </span>
                )
              ) : (
                <span className="text-xs text-muted-foreground">
                  {ref.passage_id ?? 'Source reference'}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Tutor"
        description="Ask questions grounded in a selected lecture."
      />

      <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
        <div className="space-y-4">
          <Card className="p-4">
            <div className="space-y-3">
              <div>
                <label className="text-xs text-muted-foreground" htmlFor="tutor-subject">
                  Subject
                </label>
                <select
                  id="tutor-subject"
                  className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                  value={subjectId}
                  onChange={(event) => {
                    setSubjectId(event.target.value);
                    setLectureId('');
                    setConversationId('');
                  }}
                >
                  <option value="">Select subject</option>
                  {subjects.map((subject) => (
                    <option key={subject.id} value={subject.id}>
                      {subject.name}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-xs text-muted-foreground" htmlFor="tutor-lecture">
                  Lecture
                </label>
                <select
                  id="tutor-lecture"
                  className="mt-1 w-full rounded-md border px-2 py-1 text-sm"
                  value={lectureId}
                  onChange={(event) => {
                    setLectureId(event.target.value);
                    setConversationId('');
                  }}
                  disabled={!subjectId}
                >
                  <option value="">Select lecture</option>
                  {lectures.map((lecture) => (
                    <option key={lecture.id} value={lecture.id}>
                      {lecture.title}
                    </option>
                  ))}
                </select>
              </div>

              <Button
                size="sm"
                onClick={handleCreateConversation}
                disabled={!activeLectureId || createMutation.isPending}
              >
                {createMutation.isPending ? 'Creating…' : 'New conversation'}
              </Button>

              {createMutation.isError ? (
                <p className="text-sm text-destructive">
                  {getTutorErrorMessage(createMutation.error)}
                </p>
              ) : null}
            </div>
          </Card>

          <Card className="p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold">Conversations</h2>
              <Button
                size="sm"
                variant="outline"
                className="lg:hidden"
                onClick={() => setShowHistory((value) => !value)}
              >
                {showHistory ? 'Hide' : 'Show'}
              </Button>
            </div>
            <div className={showHistory ? 'block' : 'hidden lg:block'}>
              {conversationsQuery.isLoading ? (
                <div className="space-y-2">
                  {Array.from({ length: 3 }).map((_, index) => (
                    <Skeleton key={index} className="h-12 w-full" />
                  ))}
                </div>
              ) : conversationsQuery.isError ? (
                <p className="text-sm text-destructive">
                  {getTutorErrorMessage(conversationsQuery.error)}
                </p>
              ) : conversations.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No conversations yet.
                </p>
              ) : (
                <ul className="space-y-2">
                  {conversations.map((conversation) => (
                    <li key={conversation.id}>
                      <button
                        type="button"
                        onClick={() => setConversationId(conversation.id)}
                        className={`w-full rounded-md border px-3 py-2 text-left text-sm ${
                          conversation.id === conversationId
                            ? 'border-primary bg-primary/5'
                            : ''
                        }`}
                      >
                        <span className="block font-medium">
                          {conversation.title || 'Untitled conversation'}
                        </span>
                        <span className="block text-xs text-muted-foreground">
                          {activeLectureQuery.data?.title ?? 'Lecture'}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>
        </div>

        <Card className="flex min-h-[60vh] flex-col p-4">
          <div className="mb-3 border-b pb-3">
            <h2 className="text-base font-semibold">
              {activeConversationQuery.data?.title || 'Tutor conversation'}
            </h2>
            <p className="text-xs text-muted-foreground">
              Lecture context: {activeLectureQuery.data?.title ?? 'Select a lecture'}
            </p>
            {submitMutation.data ? (
              <p className="text-xs text-muted-foreground">
                {hasRelevantContextLabel(submitMutation.data.has_relevant_context)}
              </p>
            ) : null}
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto">
            {!conversationId ? (
              <p className="text-sm text-muted-foreground">
                Select or create a conversation to begin.
              </p>
            ) : messagesQuery.isLoading ? (
              <div className="space-y-3">
                {Array.from({ length: 3 }).map((_, index) => (
                  <Skeleton key={index} className="h-16 w-full" />
                ))}
              </div>
            ) : messagesQuery.isError ? (
              <p className="text-sm text-destructive">
                {getTutorErrorMessage(messagesQuery.error)}
              </p>
            ) : messages.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No messages yet. Ask a question.
              </p>
            ) : (
              messages.map((message) => (
                <div
                  key={message.id}
                  className={
                    message.role === 'user'
                      ? 'ml-auto max-w-[85%] rounded-2xl bg-primary px-4 py-3 text-primary-foreground'
                      : 'max-w-[85%] rounded-2xl border bg-card px-4 py-3'
                  }
                >
                  <p className="whitespace-pre-wrap break-words text-sm">
                    {message.content}
                  </p>
                  {message.role === 'assistant' ? (
                    <>
                      <p className="mt-2 text-xs text-muted-foreground">
                        {hasRelevantContextLabel(
                          contextByMessage[message.id] ??
                            message.source_refs.length > 0,
                        )}
                      </p>
                      {renderSourceRefs(message.source_refs)}
                    </>
                  ) : null}
                </div>
              ))
            )}
            {submitMutation.isPending ? (
              <p className="text-sm text-muted-foreground" role="status">
                Generating answer…
              </p>
            ) : null}
            {submitMutation.isError ? (
              <FormAlert tone="error">
                <p>{getTutorErrorMessage(submitMutation.error)}</p>
              </FormAlert>
            ) : null}
          </div>

          <div className="mt-4 flex gap-2">
            <textarea
              className="min-h-[80px] flex-1 rounded-md border px-3 py-2 text-sm"
              maxLength={TUTOR_MESSAGE_MAX_LENGTH}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="Ask a question about this lecture"
              aria-label="Ask a question"
            />
            <Button
              onClick={handleSend}
              disabled={
                !conversationId ||
                !question.trim() ||
                submitMutation.isPending ||
                question.trim().length > TUTOR_MESSAGE_MAX_LENGTH
              }
            >
              {submitMutation.isPending ? 'Sending…' : 'Send'}
            </Button>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {question.trim().length}/{TUTOR_MESSAGE_MAX_LENGTH}
          </p>
          <div className="mt-2">
            <Link to="/lectures" className="text-xs text-muted-foreground underline">
              Back to lectures
            </Link>
          </div>
        </Card>
      </div>
    </div>
  );
}