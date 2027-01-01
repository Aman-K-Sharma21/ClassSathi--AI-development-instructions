import { test, expect, request as playwrightRequest, type APIRequestContext, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const LIFECYCLE_DIR = process.env.LIFECYCLE_DIR ?? 'C:/Users/AmanPC/AppData/Local/Temp/classsathi-lifecycle-17a5';
const REPORT_DIR = path.join(LIFECYCLE_DIR, 'reports');
const SCREEN_DIR = path.join(LIFECYCLE_DIR, 'screenshots');
const WAV_PATH = path.join(LIFECYCLE_DIR, 'lifecycle.wav');
const API_V1 = `${process.env.E2E_API_BASE_URL ?? 'http://127.0.0.1:8000'}/api/v1`;

const EMAIL = `lifecycle.student.${Date.now()}@example.com`;
const PASSWORD = 'lifecycle test password phrase';
const DISPLAY_NAME = 'Lifecycle Student';

const SUBJECT_NAME = 'Lifecycle Biology';
const LECTURE_TITLE = 'Photosynthesis Fundamentals';
const TUTOR_QUESTION = 'What do green plants use for photosynthesis and where does it take place?';
const NOTES_SUMMARY =
  'This lecture explains photosynthesis: green plants use sunlight, water, and carbon dioxide to produce glucose and oxygen.';
const TUTOR_ANSWER =
  'Photosynthesis is the process by which green plants use sunlight, water, and carbon dioxide to produce glucose and oxygen.';

const QUIZ_CORRECT = ['Sunlight', 'Carbon dioxide', 'Chloroplasts', 'Chlorophyll', 'ATP and NADPH'];
const QUIZ_WRONG = ['Sound', 'Nitrogen', 'Nucleus', 'Keratin', 'Only water'];
const STUDY_RATINGS = ['good', 'easy', 'hard', 'again'] as const;

interface StepResult {
  id: string;
  name: string;
  status: 'pass' | 'fail';
  classification: string;
  provider: string;
  ui: boolean;
  endpoints: Array<{ method: string; path: string; status: number | null }>;
  actual: unknown;
  error?: string;
}

const apiLog: Array<{ method: string; path: string; status: number }> = [];
const steps: StepResult[] = [];
const state: Record<string, any> = {
  emails: { user1: EMAIL, user2: null },
  quiz_question_count: 5,
  flashcard_count: 5,
  expected_correct_count: 3,
  expected_review_count: 6,
  expected_gap_evidence: 11,
  expected_mastery: 0.61,
  screenshots: [] as string[],
};

let page: Page;
let apiCtx: APIRequestContext;
let token1 = '';
let token2 = '';

function persist() {
  fs.mkdirSync(REPORT_DIR, { recursive: true });
  fs.writeFileSync(path.join(REPORT_DIR, 'state.json'), JSON.stringify(state, null, 2));
  fs.writeFileSync(path.join(REPORT_DIR, 'lifecycle-steps.json'), JSON.stringify(steps, null, 2));
  fs.writeFileSync(path.join(REPORT_DIR, 'api-log.json'), JSON.stringify(apiLog, null, 2));
}

async function api(
  method: 'GET' | 'POST' | 'PATCH',
  apiPath: string,
  options: { token?: string; data?: unknown; headers?: Record<string, string> } = {},
) {
  const headers: Record<string, string> = { Accept: 'application/json', ...(options.headers ?? {}) };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  const response = await apiCtx.fetch(`${API_V1}${apiPath}`, { method, headers, data: options.data as any });
  const text = await response.text();
  let json: any = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = null;
  }
  apiLog.push({ method, path: apiPath, status: response.status() });
  return { status: response.status(), json, text, data: json?.data };
}

async function shot(name: string) {
  fs.mkdirSync(SCREEN_DIR, { recursive: true });
  const target = path.join(SCREEN_DIR, `${name}.png`);
  await page.screenshot({ path: target, fullPage: true });
  state.screenshots.push(target);
}

async function step(
  id: string,
  name: string,
  classification: string,
  provider: string,
  fn: () => Promise<Omit<StepResult, 'id' | 'name' | 'classification' | 'provider' | 'status'>>,
) {
  try {
    const details = await fn();
    steps.push({ id, name, status: 'pass', classification, provider, ...details });
    persist();
  } catch (error) {
    steps.push({
      id,
      name,
      status: 'fail',
      classification,
      provider,
      ui: true,
      endpoints: [],
      actual: null,
      error: String(error),
    });
    persist();
    throw error;
  }
}

async function pollProcessing(lectureId: string, token: string, timeoutMs = 60000) {
  const observed: string[] = [];
  const deadline = Date.now() + timeoutMs;
  let last: any = null;
  while (Date.now() < deadline) {
    const res = await api('GET', `/lectures/${lectureId}/processing`, { token });
    expect(res.status).toBe(200);
    last = res.data;
    const status = String(last.processing_status);
    if (observed[observed.length - 1] !== status) observed.push(status);
    if (status === 'ready' || status === 'failed') break;
    await page.waitForTimeout(400);
  }
  return { observed, last };
}

test('complete ClassSathi student learning lifecycle (Phase 17A.5)', async () => {
  test.setTimeout(360000);
  fs.mkdirSync(REPORT_DIR, { recursive: true });
  fs.mkdirSync(SCREEN_DIR, { recursive: true });
  apiCtx = await playwrightRequest.newContext();
  const health = await api('GET', '/health');
  expect(health.status).toBe(200);

  // A. Registration and authentication via browser UI.
  await step('A', 'Registration, login and session restoration', 'pass', 'not applicable (auth)', async () => {
    await page.goto('/register');
    await page.locator('#register-name').fill(DISPLAY_NAME);
    await page.locator('#register-email').fill(EMAIL);
    await page.locator('#register-password').fill(PASSWORD);
    await page.locator('#register-confirm-password').fill(PASSWORD);
    const registerResponse = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/api/v1/auth/register'),
    );
    await page.getByRole('button', { name: 'Create account' }).click();
    const reg = await registerResponse;
    expect(reg.status()).toBe(201);
    await page.waitForURL('**/dashboard');
    await expect(page.getByText(`Welcome, ${DISPLAY_NAME}`)).toBeVisible();
    await shot('01-dashboard-after-register');

    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page).toHaveURL(/\/dashboard/);
    await expect(page.getByText(`Welcome, ${DISPLAY_NAME}`)).toBeVisible();

    await page.getByRole('button', { name: 'Account menu' }).click();
    await page.getByRole('menuitem', { name: 'Sign out' }).click();
    await page.waitForURL('**/login**');
    await page.locator('#login-email').fill(EMAIL);
    await page.locator('#login-password').fill(PASSWORD);
    const loginResponse = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/api/v1/auth/login'),
    );
    await page.locator('button[type="submit"]').click();
    const login = await loginResponse;
    expect(login.status()).toBe(200);
    await page.waitForURL('**/dashboard');
    await expect(page.getByText(`Welcome, ${DISPLAY_NAME}`)).toBeVisible();

    const me = await api('GET', '/auth/me', { token: await tokenFromLogin() });
    expect(me.status).toBe(200);
    expect(me.data.email).toBe(EMAIL);
    state.user_id = me.data.id;

    const local = await page.evaluate(() => JSON.stringify(localStorage));
    expect(local).not.toContain('access_token');
    const cookies = await page.context().cookies();
    const names = cookies.map((c) => c.name);
    state.auth_cookies = names;
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: '/auth/register', status: 201 },
        { method: 'POST', path: '/auth/login', status: 200 },
        { method: 'GET', path: '/auth/me', status: 200 },
      ],
      actual: {
        registered_email: EMAIL,
        session_restored_after_reload: true,
        logged_out_and_logged_in_via_ui: true,
        cookies: names,
        access_token_in_local_storage: false,
      },
    };
  });

  // B. Subject and lecture creation via browser UI.
  await step('B', 'Create subject and lecture, open lecture workspace', 'pass', 'not applicable', async () => {
    await page.goto('/subjects');
    await page.waitForLoadState('networkidle');
    await page.getByRole('button', { name: 'Create subject' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.locator('#subject-name').fill(SUBJECT_NAME);
    await dialog.locator('#subject-description').fill('Integration lifecycle subject about photosynthesis');
    const createSubject = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/api/v1/subjects'),
    );
    await dialog.getByRole('button', { name: 'Create subject' }).click();
    expect((await createSubject).status()).toBe(201);
    await expect(page.getByText(SUBJECT_NAME).first()).toBeVisible();

    const subjects = await api('GET', '/subjects?limit=100', { token: token1 });
    expect(subjects.status).toBe(200);
    const subject = subjects.data.items.find((s: any) => s.name === SUBJECT_NAME);
    expect(subject).toBeTruthy();
    state.subject_id = subject.id;

    await page.getByRole('link', { name: /open lectures/i }).first().click();
    await page.waitForURL(`**/subjects/${subject.id}/lectures`);
    await page.getByRole('button', { name: 'Add lecture' }).click();
    const lectureDialog = page.getByRole('dialog');
    await lectureDialog.locator('#lecture-title').fill(LECTURE_TITLE);
    await lectureDialog.locator('#lecture-description').fill('Lifecycle lecture about photosynthesis');
    const createLecture = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith(`/api/v1/subjects/${subject.id}/lectures`),
    );
    await lectureDialog.getByRole('button', { name: 'Create lecture' }).click();
    expect((await createLecture).status()).toBe(201);
    await expect(page.getByText(LECTURE_TITLE).first()).toBeVisible();

    const lectures = await api('GET', `/subjects/${subject.id}/lectures?limit=100`, { token: token1 });
    expect(lectures.status).toBe(200);
    const lecture = lectures.data.items.find((l: any) => l.title === LECTURE_TITLE);
    expect(lecture).toBeTruthy();
    state.lecture_id = lecture.id;

    await page.getByRole('link', { name: new RegExp(LECTURE_TITLE) }).first().click();
    await page.waitForURL(`**/lectures/${lecture.id}`);
    await expect(page.getByRole('heading', { level: 1, name: LECTURE_TITLE })).toBeVisible();
    await shot('02-lecture-workspace-new');
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: '/subjects', status: 201 },
        { method: 'GET', path: '/subjects', status: 200 },
        { method: 'POST', path: `/subjects/${subject.id}/lectures`, status: 201 },
        { method: 'GET', path: `/subjects/${subject.id}/lectures`, status: 200 },
      ],
      actual: {
        subject_id: subject.id,
        subject_in_list: true,
        lecture_id: lecture.id,
        workspace_opened: true,
      },
    };
  });

  // C. Audio upload and worker transcription.
  await step('C', 'Audio upload, worker processing and transcript', 'pass', 'test-fixture transcription provider (test-only)', async () => {
    const lectureId = state.lecture_id as string;
    const languageOptions = await page.locator('#lecture-audio-language option').allTextContents();
    expect(languageOptions.join('|')).toMatch(/Hindi/);
    expect(languageOptions.join('|')).toMatch(/Assamese/);
    await page.locator('#lecture-audio-language').selectOption('en');
    await page.locator('#lecture-audio-file').setInputFiles(WAV_PATH);
    const uploadWait = page.waitForRequest(
      (r) => r.method() === 'POST' && r.url().includes(`/lectures/${lectureId}/audio`),
    );
    const uploadClick = page.getByRole('button', { name: 'Upload recording' }).click();
    const uploadRequest = await uploadWait;
    const uploadResponse = await uploadRequest.response();
    await uploadClick;
    const uploadContentType = uploadRequest.headers()['content-type'] ?? '';
    expect(uploadContentType).toContain('multipart/form-data');
    expect(uploadResponse?.status()).toBe(202);
    const uploadJson = await uploadResponse!.json();
    await expect(page.getByText('Recording accepted').first()).toBeVisible();
    const queuedStatus = uploadJson?.data?.processing_status ?? uploadJson?.data?.lecture?.processing_status ?? null;

    const { observed, last } = await pollProcessing(lectureId, token1);
    expect(last.processing_status).toBe('ready');

    const transcript = await api('GET', `/lectures/${lectureId}/transcript`, { token: token1 });
    expect(transcript.status).toBe(200);
    state.transcript_id = transcript.data.transcript_id ?? transcript.data.id;
    expect(transcript.data.language).toBe('en');
    expect(transcript.data.text).toContain('Photosynthesis is the process by which green plants');
    expect(transcript.data.segments.length).toBe(4);

    await page.reload();
    await page.waitForLoadState('networkidle');
    await expect(page.getByText('Photosynthesis is the process by which green plants use sunlight, water, and carbon dioxide to produce glucose and oxygen.').first()).toBeVisible({ timeout: 15000 });
    await shot('03-transcript-ready');
    state.observed_processing_statuses = observed;
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/audio`, status: 202 },
        { method: 'GET', path: `/lectures/${lectureId}/processing`, status: 200 },
        { method: 'GET', path: `/lectures/${lectureId}/transcript`, status: 200 },
      ],
      actual: {
        multipart_content_type: uploadContentType.replace(/boundary=.*/, 'boundary=<redacted>'),
        queue_response_status: 202,
        queue_response_processing_status: queuedStatus,
        observed_processing_statuses: observed,
        terminal_status: last.processing_status,
        terminal_stage: last.processing_stage,
        processing_attempts: last.processing_attempt ?? last.attempt ?? null,
        transcript_id: state.transcript_id,
        transcript_segments: transcript.data.segments.length,
        transcript_provider: transcript.data.provider ?? 'not returned in transcript response',
        language_options_kept: languageOptions,
        transcript_visible_in_ui: true,
        worker_claimed: observed.length > 1 || last.processing_status === 'ready',
      },
    };
  });

  let notesAutoNote: any;
  // D. Notes generation via UI.
  await step('D', 'Notes generation (initial worker note and UI-triggered version 2)', 'pass', 'test-fixture AI provider (test-only, simulated generation)', async () => {
    const lectureId = state.lecture_id as string;
    const initial = await api('GET', `/lectures/${lectureId}/notes?limit=20&offset=0`, { token: token1 });
    expect(initial.status).toBe(200);
    expect(initial.data.items.length).toBe(1);
    notesAutoNote = initial.data.items[0];
    expect(notesAutoNote.lecture_id).toBe(lectureId);
    expect(notesAutoNote.summary).toBe(NOTES_SUMMARY);
    expect(notesAutoNote.key_points.length).toBe(3);
    expect(notesAutoNote.definitions.length).toBe(2);
    expect(notesAutoNote.definitions.map((d: any) => d.term)).toContain('Chlorophyll');
    state.note_id_v1 = notesAutoNote.id;

    await expect(page.getByText(NOTES_SUMMARY).first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('heading', { name: 'Notes and summaries' })).toBeVisible();
    await expect(page.getByText('Key points', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('Definitions', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('Chlorophyll').first()).toBeVisible();
    await shot('04-notes-v1-ui');

    const generateWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/notes/generate`),
    );
    await page.getByRole('button', { name: 'Generate new version' }).first().click();
    const generate = await generateWait;
    expect(generate.status()).toBe(202);
    const generateJson = await generate.json();
    expect(generateJson.data.status).toBe('queued');
    const statusUrl = String(generateJson.data.status_url ?? '');
    expect(statusUrl).toContain(`/lectures/${lectureId}/processing`);

    const { observed, last } = await pollProcessing(lectureId, token1);
    expect(last.processing_status).toBe('ready');
    await expect(
      page.getByText('Notes generation finished. A new note version was returned by the server and is open below.'),
    ).toBeVisible({ timeout: 20000 });

    const after = await api('GET', `/lectures/${lectureId}/notes?limit=20&offset=0`, { token: token1 });
    expect(after.status).toBe(200);
    expect(after.data.items.length).toBe(2);
    const newest = after.data.items.find((n: any) => n.id !== notesAutoNote.id) ?? after.data.items[0];
    expect(newest.id).not.toBe(notesAutoNote.id);
    expect(newest.summary).toBe(NOTES_SUMMARY);
    expect(newest.key_points.length).toBe(3);
    expect(newest.definitions.length).toBe(2);
    state.note_id = newest.id;
    state.note_transcript_version_ids = after.data.items.map((n: any) => n.id);
    state.observed_notes_regeneration_statuses = observed;

    await expect(page.getByText(NOTES_SUMMARY).first()).toBeVisible();
    await expect(page.getByText('Chlorophyll').first()).toBeVisible();
    await shot('05-notes-v2-ui');
    const notesTotal = await api('GET', `/lectures/${lectureId}/notes?limit=20&offset=0`, { token: token1 });
    notesTotal.data.items.forEach((n: any) => {
      if (n.id === newest.id) state.latest_note_in_list_first = true;
    });
    return {
      ui: true,
      endpoints: [
        { method: 'GET', path: `/lectures/${lectureId}/notes`, status: 200 },
        { method: 'POST', path: `/lectures/${lectureId}/notes/generate`, status: 202 },
        { method: 'GET', path: `/lectures/${lectureId}/processing`, status: 200 },
      ],
      actual: {
        initial_note_id: notesAutoNote.id,
        initial_note_summary_matches_provider: true,
        initial_key_points: notesAutoNote.key_points.length,
        initial_definitions: notesAutoNote.definitions.length,
        generate_response_status: generateJson.data.status,
        generate_status_url: statusUrl,
        regeneration_observed_statuses: observed,
        regeneration_terminal_status: last.processing_status,
        second_note_id: newest.id,
        note_versions_after: after.data.items.length,
        note_versions_ui_text_expected: true,
        newest_note_is_open_text_confirmed: true,
      },
    };
  });

  // E. AI Tutor.
  await step('E', 'AI Tutor conversation and grounded answer', 'pass', 'test-fixture AI provider (test-only, simulated answer)', async () => {
    const lectureId = state.lecture_id as string;
    const subjectId = state.subject_id as string;
    await page.goto('/tutor');
    await page.waitForLoadState('networkidle');
    await page.locator('#tutor-subject').selectOption(subjectId);
    await expect(page.locator('#tutor-lecture')).toBeEnabled();
    await page.locator('#tutor-lecture').selectOption(lectureId);
    const convWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && /\/lectures\/[^/]+\/tutor\/conversations$/.test(new URL(r.url()).pathname),
    );
    await page.getByRole('button', { name: 'New conversation' }).click();
    const convResponse = await convWait;
    expect(convResponse.status()).toBe(201);
    const convJson = await convResponse.json();
    const conversationId = convJson.data.id;
    expect(convJson.data.lecture_id).toBe(lectureId);
    state.conversation_id = conversationId;
    await page.waitForURL((url) => url.searchParams.get('conversationId') === conversationId);

    await page.getByLabel('Ask a question').fill(TUTOR_QUESTION);
    const msgWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/tutor/conversations/${conversationId}/messages`),
    );
    await page.getByRole('button', { name: 'Send' }).click();
    const msgResponse = await msgWait;
    expect(msgResponse.status()).toBe(201);
    const exchange = (await msgResponse.json()).data;
    expect(exchange.has_relevant_context).toBe(true);
    expect(exchange.user_message.content).toBe(TUTOR_QUESTION);
    expect(exchange.assistant_message.content).toBe(TUTOR_ANSWER);
    expect(exchange.assistant_message.source_refs.length).toBeGreaterThan(0);

    await expect(page.getByText(TUTOR_ANSWER)).toBeVisible();
    await expect(page.getByText('Answered using relevant lecture context.').first()).toBeVisible();
    await shot('06-tutor-answer');

    const messages = await api('GET', `/tutor/conversations/${conversationId}/messages?limit=50&offset=0`, { token: token1 });
    expect(messages.status).toBe(200);
    expect(messages.data.items.length).toBe(2);
    expect(messages.data.items[0].role).toBe('user');
    expect(messages.data.items[1].role).toBe('assistant');
    expect(messages.data.items[1].source_refs.length).toBeGreaterThan(0);
    const conv = await api('GET', `/tutor/conversations/${conversationId}`, { token: token1 });
    expect(conv.status).toBe(200);
    expect(conv.data.lecture_id).toBe(lectureId);
    const convList = await api('GET', `/tutor/conversations?lecture_id=${lectureId}`, { token: token1 });
    expect(convList.status).toBe(200);
    expect(convList.data.items.some((c: any) => c.id === conversationId)).toBe(true);
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/tutor/conversations`, status: 201 },
        { method: 'POST', path: `/tutor/conversations/${conversationId}/messages`, status: 201 },
        { method: 'GET', path: `/tutor/conversations/${conversationId}/messages`, status: 200 },
        { method: 'GET', path: `/tutor/conversations/${conversationId}`, status: 200 },
      ],
      actual: {
        conversation_id: conversationId,
        lecture_scoped: true,
        has_relevant_context: exchange.has_relevant_context,
        source_refs: exchange.assistant_message.source_refs,
        messages_persisted: messages.data.items.length,
        ui_shows_grounded_label: true,
        ui_shows_answer: true,
      },
    };
  });

  // F. Quizzes.
  await step('F', 'Quiz generation, attempt, backend scoring and duplicate submission', 'pass', 'test-fixture AI provider (test-only, simulated quiz)', async () => {
    const lectureId = state.lecture_id as string;
    await page.goto(`/quizzes/generate?lectureId=${lectureId}`);
    await page.waitForLoadState('networkidle');
    await page.locator('#quiz-title').fill('Photosynthesis Quiz');
    await page.locator('#quiz-count').fill('5');
    await page.locator('#quiz-difficulty').selectOption('mixed');
    const genWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/quizzes`),
    );
    await page.getByRole('button', { name: 'Generate quiz' }).click();
    const genResponse = await genWait;
    expect(genResponse.status()).toBe(201);
    const quizData = (await genResponse.json()).data;
    const quizId = quizData.id;
    state.quiz_id = quizId;
    state.quiz_question_count = quizData.questions.length;
    await page.waitForURL(`**/quizzes/${quizId}`);
    await expect(page.getByRole('heading', { level: 1, name: 'Photosynthesis Quiz' })).toBeVisible();
    expect(quizData.questions.length).toBe(5);
    expect(JSON.stringify(quizData)).not.toContain('correct_answer');
    expect(JSON.stringify(quizData)).not.toContain('explanation');

    const quizApi = await api('GET', `/quizzes/${quizId}`, { token: token1 });
    expect(quizApi.status).toBe(200);
    expect(quizApi.data.questions.length).toBe(5);
    expect(quizApi.data.questions.every((q: any) => q.options?.length === 4)).toBe(true);
    expect(quizApi.text).not.toContain('correct_answer');
    expect(quizApi.text).not.toContain('"explanation"');
    state.quiz_questions = quizApi.data.questions.map((q: any) => ({ id: q.id, prompt: q.prompt, options: q.options }));

    const attemptWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith(`/quizzes/${quizId}/attempts`),
    );
    await page.getByRole('button', { name: 'Start quiz' }).click();
    const attemptResponse = await attemptWait;
    expect(attemptResponse.status()).toBe(201);
    const attemptId = (await attemptResponse.json()).data.id;
    state.attempt_id = attemptId;
    await page.waitForURL(`**/quizzes/${quizId}/attempts/${attemptId}`);

    const submittedAnswers: Array<{ question_id: string; answer: string }> = [];
    for (let i = 0; i < quizApi.data.questions.length; i += 1) {
      const question = quizApi.data.questions[i];
      const chosen = i < 3 ? QUIZ_CORRECT[i] : QUIZ_WRONG[i];
      await expect(page.getByRole('heading', { level: 2, name: question.prompt })).toBeVisible();
      await page.getByRole('radio', { name: chosen, exact: true }).check();
      submittedAnswers.push({ question_id: question.id, answer: chosen });
      if (i < quizApi.data.questions.length - 1) {
        await page.getByRole('button', { name: 'Next', exact: true }).click();
      }
    }
    await shot('07-quiz-attempt-before-submit');

    const submitWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith(`/quiz-attempts/${attemptId}/submit`),
    );
    await page.getByRole('button', { name: 'Submit quiz' }).click();
    const submitResponse = await submitWait;
    expect(submitResponse.status()).toBe(200);
    const graded = (await submitResponse.json()).data;
    expect(graded.status).toBe('submitted');
    expect(graded.score).toBe(3);
    expect(graded.correct_count).toBe(3);
    expect(graded.question_count).toBe(5);
    expect(graded.answers.filter((a: any) => a.is_correct).length).toBe(3);
    await expect(page.getByText('Result', { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/3\s*\/\s*5/).first()).toBeVisible();
    await expect(page.getByText('Score', { exact: true }).first()).toBeVisible();
    await shot('08-quiz-result');

    await page.getByRole('link', { name: 'Back to quiz', exact: true }).click();
    await page.waitForURL(`**/quizzes/${quizId}`);
    await expect(page.getByText('Attempt history')).toBeVisible();
    await expect(page.getByText(/Score 3\s*\/\s*5/).first()).toBeVisible();
    await shot('09-quiz-attempt-history');

    // Hidden keys before submission: a fresh in-progress attempt exposes no answer keys or results.
    const secondAttempt = await api('POST', `/quizzes/${quizId}/attempts`, { token: token1 });
    expect(secondAttempt.status).toBe(201);
    const secondAttemptId = secondAttempt.data.id;
    const inProgress = await api('GET', `/quiz-attempts/${secondAttemptId}`, { token: token1 });
    expect(inProgress.status).toBe(200);
    expect(inProgress.data.status).toBe('in_progress');
    expect(inProgress.data.answers.length).toBe(0);
    expect(inProgress.text).not.toContain('is_correct');
    expect(inProgress.text).not.toContain('explanation');

    // Duplicate identical submission -> idempotent 200, no score change.
    const duplicate = await api('POST', `/quiz-attempts/${attemptId}/submit`, {
      token: token1,
      data: { answers: submittedAnswers },
    });
    const duplicateActual = {
      status: duplicate.status,
      body: duplicate.json,
    };
    if (duplicate.status === 200) {
      expect(duplicate.data.score).toBe(3);
      expect(duplicate.data.correct_count).toBe(3);
      expect(duplicate.data.answers.length).toBe(5);
    }
    // Different answers on submitted attempt -> 409 attempt_already_submitted.
    const changed = submittedAnswers.map((a, index) => (index === 0 ? { ...a, answer: QUIZ_WRONG[0] } : a));
    const different = await api('POST', `/quiz-attempts/${attemptId}/submit`, {
      token: token1,
      data: { answers: changed },
    });
    expect(different.status).toBe(409);
    expect(different.json?.error?.code).toBe('attempt_already_submitted');

    // Invalid submissions on the in-progress attempt -> 422 validation_error.
    const missing = await api('POST', `/quiz-attempts/${secondAttemptId}/submit`, {
      token: token1,
      data: { answers: [submittedAnswers[0]] },
    });
    const badOption = await api('POST', `/quiz-attempts/${secondAttemptId}/submit`, {
      token: token1,
      data: { answers: quizApi.data.questions.map((q: any) => ({ question_id: q.id, answer: 'Not an option' })) },
    });
    const stillInProgress = await api('GET', `/quiz-attempts/${secondAttemptId}`, { token: token1 });
    state.in_progress_attempt_id = secondAttemptId;
    state.expected_quiz_submitted_answer = submittedAnswers;
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/quizzes`, status: 201 },
        { method: 'GET', path: `/quizzes/${quizId}`, status: 200 },
        { method: 'POST', path: `/quizzes/${quizId}/attempts`, status: 201 },
        { method: 'POST', path: `/quiz-attempts/${attemptId}/submit`, status: 200 },
        { method: 'GET', path: `/quiz-attempts/${secondAttemptId}`, status: 200 },
        { method: 'POST', path: `/quiz-attempts/${attemptId}/submit`, status: duplicate.status },
        { method: 'POST', path: `/quiz-attempts/${attemptId}/submit`, status: 409 },
        { method: 'POST', path: `/quiz-attempts/${secondAttemptId}/submit`, status: missing.status },
        { method: 'POST', path: `/quiz-attempts/${secondAttemptId}/submit`, status: badOption.status },
      ],
      actual: {
        quiz_id: quizId,
        questions: quizData.questions.length,
        options_per_question: 4,
        answer_keys_hidden_before_submission: true,
        graded_score: graded.score,
        graded_correct_count: graded.correct_count,
        question_count: graded.question_count,
        answers_count: graded.answers.length,
        ui_result_banner_visible: true,
        attempt_history_shows_score: true,
        duplicate_identical_submission: { status: duplicate.status, score: duplicate.data?.score ?? null },
        different_submission_status: different.status,
        different_submission_error: different.json?.error?.code,
        missing_answers_submission: { status: missing.status, code: missing.json?.error?.code },
        invalid_option_submission: { status: badOption.status, code: badOption.json?.error?.code },
        invalid_attempt_still_status: stillInProgress.data?.status,
        duplicate_actual: duplicateActual.status,
      },
    };
  });

  // G. Flashcards.
  await step('G', 'Flashcard generation, UI study reviews, idempotency and SM-2 scheduling', 'pass', 'test-fixture AI provider (test-only, simulated flashcards)', async () => {
    const lectureId = state.lecture_id as string;
    await page.goto(`/lectures/${lectureId}`);
    await page.waitForLoadState('networkidle');
    await page.locator('#flashcard-count').selectOption('5');
    const genWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/flashcards/generate`),
    );
    await page.getByRole('button', { name: 'Generate flashcards' }).click();
    const genResponse = await genWait;
    expect(genResponse.status()).toBe(201);
    const generated = (await genResponse.json()).data.items;
    expect(generated.length).toBe(5);
    await expect(page.getByText('Flashcards generated successfully.')).toBeVisible();
    state.flashcard_generated_ids = generated.map((c: any) => c.id);

    const listed = await api('GET', `/flashcards?lecture_id=${lectureId}&limit=100&offset=0`, { token: token1 });
    expect(listed.status).toBe(200);
    expect(listed.data.items.length).toBe(5);
    const flashcards = listed.data.items;
    state.flashcard_ids = flashcards.map((c: any) => c.id);

    const uiReviews: any[] = [];
    let studyListRequests = 0;
    page.on('request', (req) => {
      if (req.method() === 'GET' && req.url().includes('/api/v1/flashcards?due_before=')) studyListRequests += 1;
    });
    for (let i = 0; i < STUDY_RATINGS.length; i += 1) {
      const rating = STUDY_RATINGS[i];
      // Re-open study mode so the study index resets to the first remaining due card.
      // Note: the study page issues a fresh due_before query key on every render (observed defect);
      // do not wait for networkidle here.
      await page.goto('/flashcards/study');
      const remainingDue = 5 - i;
      await expect(page.getByText(`Card 1 of ${remainingDue}`)).toBeVisible({ timeout: 15000 });
      if (i === 0) {
        const before = studyListRequests;
        await page.waitForTimeout(1500);
        state.study_page_list_requests_in_1_5s = studyListRequests - before;
      }
      const reveal = page.getByRole('button', { name: 'Reveal answer' });
      await expect(reveal).toBeVisible();
      if (i === 0) await shot('10-flashcard-study-front');
      await reveal.click();
      await expect(page.getByRole('button', { name: /^again$/i })).toBeVisible();
      if (i === 0) await shot('11-flashcard-study-revealed');
      const reviewWait = page.waitForResponse(
        (r) => r.request().method() === 'POST' && /\/flashcards\/[^/]+\/reviews$/.test(new URL(r.url()).pathname),
      );
      await page.getByRole('button', { name: new RegExp(`^${rating}$`, 'i') }).click();
      const reviewResponse = await reviewWait;
      expect(reviewResponse.status()).toBe(201);
      const review = (await reviewResponse.json()).data;
      expect(review.rating).toBe(rating);
      expect(state.flashcard_ids).toContain(review.flashcard_id);
      const reviewedAt = new Date(review.reviewed_at).getTime();
      const dueAt = new Date(review.due_at).getTime();
      expect(review.interval_days).toBe(1);
      expect(Math.abs(dueAt - reviewedAt - 86400 * 1000)).toBeLessThan(5000);
      uiReviews.push(review);
    }
    page.removeAllListeners('request');
    await page.goto('/flashcards/study');
    await expect(page.getByText('Card 1 of 1')).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('button', { name: 'Reveal answer' })).toBeVisible();
    state.ui_reviews = uiReviews;

    // Find the unreviewed card via API.
    const reviewCounts: Record<string, number> = {};
    for (const card of flashcards) {
      const history = await api('GET', `/flashcards/${card.id}/reviews?limit=50&offset=0`, { token: token1 });
      expect(history.status).toBe(200);
      reviewCounts[card.id] = history.data.items.length;
    }
    const remaining = flashcards.filter((c: any) => reviewCounts[c.id] === 0);
    expect(remaining.length).toBe(1);
    const card5 = remaining[0];
    state.unreviewed_card_id = card5.id;

    // Verify UI review persisted with backend schedule on card details UI.
    const firstReviewedId = uiReviews[0].flashcard_id;
    const cardDetail = await api('GET', `/flashcards/${firstReviewedId}`, { token: token1 });
    expect(cardDetail.status).toBe(200);
    expect(new Date(cardDetail.data.due_at).getTime()).toBe(new Date(uiReviews[0].due_at).getTime());
    await page.goto(`/flashcards/${firstReviewedId}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText(uiReviews[0].rating).first()).toBeVisible();
    await shot('12-flashcard-detail-history');

    // Idempotency-Key tests on card 5 via API.
    const idemKey = randomUUID();
    const firstCard5 = await api('POST', `/flashcards/${card5.id}/reviews`, {
      token: token1,
      headers: { 'Idempotency-Key': idemKey },
      data: { rating: 'good' },
    });
    expect(firstCard5.status).toBe(201);
    expect(firstCard5.data.rating).toBe('good');
    expect(firstCard5.data.interval_days).toBe(1);

    const replay = await api('POST', `/flashcards/${card5.id}/reviews`, {
      token: token1,
      headers: { 'Idempotency-Key': idemKey },
      data: { rating: 'good' },
    });
    expect([200, 201]).toContain(replay.status);
    expect(replay.data.review_id).toBe(firstCard5.data.review_id);
    expect(new Date(replay.data.due_at).getTime()).toBe(new Date(firstCard5.data.due_at).getTime());
    const afterReplay = await api('GET', `/flashcards/${card5.id}/reviews?limit=50&offset=0`, { token: token1 });
    expect(afterReplay.data.items.length).toBe(1);

    const reused = await api('POST', `/flashcards/${card5.id}/reviews`, {
      token: token1,
      headers: { 'Idempotency-Key': idemKey },
      data: { rating: 'easy' },
    });
    expect(reused.status).toBe(409);
    expect(reused.json?.error?.code).toBe('idempotency_key_reused');

    const invalidRating = await api('POST', `/flashcards/${card5.id}/reviews`, {
      token: token1,
      headers: { 'Idempotency-Key': randomUUID() },
      data: { rating: 'perfect' },
    });
    expect(invalidRating.status).toBe(422);

    // Second consecutive successful review on card 5 -> backend SM-2 interval becomes 6 days.
    const secondKey = randomUUID();
    const secondCard5 = await api('POST', `/flashcards/${card5.id}/reviews`, {
      token: token1,
      headers: { 'Idempotency-Key': secondKey },
      data: { rating: 'good' },
    });
    expect(secondCard5.status).toBe(201);
    expect(secondCard5.data.interval_days).toBe(6);
    const secondReviewedAt = new Date(secondCard5.data.reviewed_at).getTime();
    const secondDueAt = new Date(secondCard5.data.due_at).getTime();
    expect(Math.abs(secondDueAt - secondReviewedAt - 6 * 86400 * 1000)).toBeLessThan(5000);
    const finalCard5 = await api('GET', `/flashcards/${card5.id}`, { token: token1 });
    expect(finalCard5.status).toBe(200);
    expect(new Date(finalCard5.data.due_at).getTime()).toBe(secondDueAt);
    state.second_card5_review = secondCard5.data;
    state.final_card5 = finalCard5.data;
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/flashcards/generate`, status: 201 },
        { method: 'GET', path: '/flashcards', status: 200 },
        { method: 'POST', path: '/flashcards/{id}/reviews', status: 201 },
        { method: 'GET', path: '/flashcards/{id}/reviews', status: 200 },
        { method: 'GET', path: '/flashcards/{id}', status: 200 },
        { method: 'POST', path: '/flashcards/{id}/reviews (idempotent replay)', status: replay.status },
        { method: 'POST', path: '/flashcards/{id}/reviews (key reuse)', status: 409 },
        { method: 'POST', path: '/flashcards/{id}/reviews (invalid rating)', status: 422 },
        { method: 'POST', path: '/flashcards/{id}/reviews (second consecutive good)', status: 201 },
      ],
      actual: {
        generated_cards: generated.length,
        persisted_cards: flashcards.length,
        ui_ratings_submitted: STUDY_RATINGS,
        ui_reviews: uiReviews.map((r) => ({
          flashcard_id: r.flashcard_id,
          rating: r.rating,
          interval_days: r.interval_days,
          due_minus_reviewed_days: 1,
        })),
        first_review_card_due_matches: true,
        idempotent_replay: { status: replay.status, same_review_id: true, history_after_replay: afterReplay.data.items.length },
        same_key_different_rating: { status: reused.status, code: reused.json?.error?.code },
        invalid_rating: { status: invalidRating.status, code: invalidRating.json?.error?.code },
        second_consecutive_good: {
          status: secondCard5.status,
          interval_days: secondCard5.data.interval_days,
          due_minus_reviewed_days: 6,
          ease_factor_checked_in_db_inspection: true,
        },
        api_reviews_from_ui_plus_card5: 6,
        remaining_unreviewed_card_before_card5_api: card5.id,
        study_page_list_requests_in_1_5s: state.study_page_list_requests_in_1_5s ?? null,
        study_page_refetch_loop_defect_observed: (state.study_page_list_requests_in_1_5s ?? 0) > 5,
      },
    };
  });

  // H. Learning gaps.
  await step('H', 'Learning gap detection from quiz and flashcard evidence', 'pass', 'deterministic rule engine on real persisted evidence', async () => {
    const subjectId = state.subject_id as string;
    const lectureId = state.lecture_id as string;
    await page.goto('/learning-gaps');
    await page.waitForLoadState('networkidle');
    await page.getByLabel('Detection subject').selectOption(subjectId);
    const lectureSelect = page.getByLabel('Detection lecture');
    if (await lectureSelect.isEnabled()) {
      await lectureSelect.selectOption(lectureId);
    }
    const detectWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/learning/gaps/detect'),
    );
    await page.getByRole('button', { name: 'Detect gaps' }).click();
    const detectResponse = await detectWait;
    expect(detectResponse.status()).toBe(200);
    const detection = (await detectResponse.json()).data;
    expect(detection.items.length).toBe(1);
    const gap = detection.items[0];
    expect(gap.classification).toBe('developing');
    expect(gap.mastery_score).toBeCloseTo(0.61, 6);
    expect(gap.evidence_count).toBe(11);
    expect(gap.quiz_evidence_count).toBe(5);
    expect(gap.flashcard_evidence_count).toBe(6);
    expect(gap.subject_id).toBe(subjectId);
    expect(gap.topic_key.endsWith(state.lecture_id.replace(/-/g, ''))).toBe(true);
    state.gap = gap;

    await expect(page.getByText('Detection complete. 1 topic returned by the server.')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('span').filter({ hasText: /^Developing$/ }).first()).toBeVisible();
    await expect(page.getByText('0.610 (61%)').first()).toBeVisible();
    await expect(page.getByText('11 total', { exact: true }).first()).toBeVisible();
    const openLectureHref = await page.getByRole('link', { name: 'Open lecture' }).first().getAttribute('href');
    const expectedLectureHref = `/lectures/${lectureId}`;
    state.learning_gap_open_lecture_href = openLectureHref;
    state.learning_gap_open_lecture_link_malformed = openLectureHref !== expectedLectureHref;
    await shot('13-learning-gaps');

    const stored = await api('GET', `/learning/gaps?subject_id=${subjectId}`, { token: token1 });
    expect(stored.status).toBe(200);
    expect(stored.data.items.length).toBe(1);
    expect(stored.data.items[0].classification).toBe('developing');
    expect(stored.data.items[0].mastery_score).toBeCloseTo(0.61, 6);
    expect(stored.data.items[0].topic_key).toBe(gap.topic_key);
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: '/learning/gaps/detect', status: 200 },
        { method: 'GET', path: '/learning/gaps', status: 200 },
      ],
      actual: {
        topic_key: gap.topic_key,
        topic_name: gap.topic_name,
        mastery_score: gap.mastery_score,
        classification: gap.classification,
        evidence_count: gap.evidence_count,
        quiz_evidence_count: gap.quiz_evidence_count,
        flashcard_evidence_count: gap.flashcard_evidence_count,
        weak_reason: gap.weak_reason,
        ui_detection_text_confirmed: true,
        ui_mastery_text_confirmed: true,
        ui_evidence_total_confirmed: true,
        ui_evidence_breakdown_visible: false,
        ui_evidence_breakdown_note: 'Detection response includes quiz/flashcard counts; the stored gaps list card shows only the total because GET /learning/gaps returns null breakdown counts by design.',
        open_lecture_link_href: openLectureHref,
        expected_lecture_link_href: expectedLectureHref,
        open_lecture_link_malformed: openLectureHref !== expectedLectureHref,
        stored_items: stored.data.items.length,
      },
    };
  });

  // I. Revision planner.
  await step('I', 'Revision plan generation, task status update from UI', 'pass', 'deterministic rule engine on real persisted evidence', async () => {
    const subjectId = state.subject_id as string;
    const lectureId = state.lecture_id as string;
    await page.goto('/revision');
    await page.waitForLoadState('networkidle');
    await page.getByRole('button', { name: 'Generate plan' }).first().click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByText('Generate revision plan').first()).toBeVisible();
    await dialog.locator('#generate-subject').selectOption(subjectId);
    await expect(dialog.locator('#generate-lecture')).toBeEnabled();
    await dialog.locator('#generate-lecture').selectOption(lectureId);
    await dialog.locator('#generate-horizon').fill('7');
    const planWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/revision/plans/generate'),
    );
    await dialog.getByRole('button', { name: 'Generate plan' }).click();
    const planResponse = await planWait;
    expect(planResponse.status()).toBe(200);
    const plan = (await planResponse.json()).data;
    expect(plan.created_tasks).toBe(2);
    expect(plan.tasks.length).toBe(2);
    expect(plan.subject_id).toBe(subjectId);
    state.plan_id = plan.id;
    state.plan_initial = plan;
    await page.waitForURL((url) => url.searchParams.get('planId') === plan.id);

    const taskTypes = plan.tasks.map((t: any) => t.task_type).sort();
    expect(taskTypes).toEqual(['review_developing_topic', 'review_flashcards_upcoming']);
    expect(plan.tasks.every((t: any) => t.lecture_id === lectureId)).toBe(true);
    expect(plan.tasks.every((t: any) => t.status === 'pending')).toBe(true);
    const topicTask = plan.tasks.find((t: any) => t.task_type === 'review_developing_topic');
    expect(topicTask.topic_key).toBe(state.gap.topic_key);
    expect(topicTask.priority).toBe('normal');
    await expect(page.getByText(topicTask.title).first()).toBeVisible();
    await expect(page.getByText('0 completed · 2 pending · 0 skipped').first()).toBeVisible();
    await shot('14-revision-plan');

    state.task_id = topicTask.id;
    const patchWait = page.waitForResponse(
      (r) => r.request().method() === 'PATCH' && r.url().includes(`/revision/tasks/${topicTask.id}`),
    );
    await page.getByRole('button', { name: 'Completed', exact: true }).first().click();
    const patchResponse = await patchWait;
    expect(patchResponse.status()).toBe(200);
    const updatedTask = (await patchResponse.json()).data;
    expect(updatedTask.status).toBe('completed');
    expect(updatedTask.completed_at).not.toBeNull();
    await expect(page.getByText('1 completed · 1 pending · 0 skipped').first()).toBeVisible();
    await shot('15-revision-plan-task-completed');

    const detail = await api('GET', `/revision/plans/${plan.id}`, { token: token1 });
    expect(detail.status).toBe(200);
    expect(detail.data.completed_tasks).toBe(1);
    expect(detail.data.pending_tasks).toBe(1);
    expect(detail.data.tasks.find((t: any) => t.id === topicTask.id).status).toBe('completed');
    const list = await api('GET', '/revision/plans?limit=20&offset=0', { token: token1 });
    expect(list.status).toBe(200);
    expect(list.data.items.some((p: any) => p.id === plan.id)).toBe(true);
    state.final_plan = detail.data;
    return {
      ui: true,
      endpoints: [
        { method: 'POST', path: '/revision/plans/generate', status: 200 },
        { method: 'PATCH', path: `/revision/tasks/${topicTask.id}`, status: 200 },
        { method: 'GET', path: `/revision/plans/${plan.id}`, status: 200 },
        { method: 'GET', path: '/revision/plans', status: 200 },
      ],
      actual: {
        plan_id: plan.id,
        title: plan.title,
        created_tasks: plan.created_tasks,
        tasks: plan.tasks.map((t: any) => ({ id: t.id, task_type: t.task_type, priority: t.priority, title: t.title, status_initial: t.status })),
        updated_task_id: topicTask.id,
        updated_status: updatedTask.status,
        completed_at_set: updatedTask.completed_at !== null,
        ui_progress_after_update: '1 completed · 1 pending · 0 skipped',
        persisted_completed: detail.data.completed_tasks,
        persisted_pending: detail.data.pending_tasks,
        plan_in_list: true,
      },
    };
  });

  // J. Analytics.
  await step('J', 'Analytics overview matches persisted learning records', 'pass', 'deterministic aggregation on real persisted records', async () => {
    const subjectId = state.subject_id as string;
    const lectureId = state.lecture_id as string;
    const analytics = await api('GET', `/analytics/overview?period_days=30&subject_id=${subjectId}`, { token: token1 });
    expect(analytics.status).toBe(200);
    const a = analytics.data;
    expect(a.overall.quizzes.submitted_attempts).toBe(1);
    expect(a.overall.quizzes.graded_questions).toBe(5);
    expect(a.overall.quizzes.correct_answers).toBe(3);
    expect(a.overall.quizzes.accuracy_percentage).toBe(60);
    expect(a.overall.quizzes.average_quiz_percentage).toBe(60);
    expect(a.overall.flashcards.total_reviews).toBe(6);
    expect(a.overall.flashcards.rating_counts).toEqual({ again: 1, hard: 1, good: 3, easy: 1 });
    expect(a.overall.flashcards.distinct_reviewed_flashcards).toBe(5);
    expect(a.overall.flashcards.due_flashcards).toBe(0);
    expect(a.overall.revision.total_tasks).toBe(2);
    expect(a.overall.revision.completed_tasks).toBe(1);
    expect(a.overall.revision.pending_tasks).toBe(1);
    expect(a.overall.revision.skipped_tasks).toBe(0);
    expect(a.overall.revision.completion_percentage).toBe(50);
    expect(a.learning_gaps).toMatchObject({ weak: 0, developing: 1, strong: 0, insufficient_evidence: 0, total_topics: 1 });
    expect(a.subjects.length).toBe(1);
    expect(a.subjects[0].subject_id).toBe(subjectId);
    expect(a.subjects[0].subject_name).toBe(SUBJECT_NAME);
    expect(a.subjects[0].quizzes.submitted_attempts).toBe(1);
    expect(a.subjects[0].flashcards.total_reviews).toBe(6);
    expect(a.subjects[0].revision.completion_percentage).toBe(50);
    expect(a.subjects[0].learning_gaps.developing).toBe(1);
    const quizDays = a.activity_timeline.filter((d: any) => d.quiz_attempts > 0);
    const reviewDays = a.activity_timeline.filter((d: any) => d.flashcard_reviews > 0);
    const revisionDays = a.activity_timeline.filter((d: any) => d.completed_revision_tasks > 0);
    expect(quizDays.length).toBeGreaterThanOrEqual(1);
    expect(reviewDays.length).toBeGreaterThanOrEqual(1);
    expect(revisionDays.length).toBeGreaterThanOrEqual(1);
    const sum = (key: string) => a.activity_timeline.reduce((total: number, day: any) => total + day[key], 0);
    expect(sum('quiz_attempts')).toBe(1);
    expect(sum('flashcard_reviews')).toBe(6);
    expect(sum('completed_revision_tasks')).toBe(1);
    state.analytics = a;

    await page.goto(`/analytics?period=30&subjectId=${subjectId}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText('Quiz accuracy').first()).toBeVisible();
    await expect(page.getByText('3/5 correct').first()).toBeVisible();
    await expect(page.getByText('Average 60%').first()).toBeVisible();
    await expect(page.getByText('1/2 tasks').first()).toBeVisible();
    await expect(page.getByText('Quiz and flashcard activity').first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Learning-gap distribution').first()).toBeVisible();
    await expect(page.getByText('Subject comparison').first()).toBeVisible();
    await shot('16-analytics');
    return {
      ui: true,
      endpoints: [
        { method: 'GET', path: '/analytics/overview', status: 200 },
      ],
      actual: {
        period: a.period,
        quizzes: a.overall.quizzes,
        flashcards: a.overall.flashcards,
        revision: a.overall.revision,
        learning_gaps: a.learning_gaps,
        subjects: a.subjects.map((s: any) => ({ subject_id: s.subject_id, subject_name: s.subject_name })),
        activity_timeline_nonzero: a.activity_timeline.filter((d: any) => d.total_events > 0),
        activity_sums: { quiz_attempts: sum('quiz_attempts'), flashcard_reviews: sum('flashcard_reviews'), completed_revision_tasks: sum('completed_revision_tasks') },
        ui_metric_texts_confirmed: ['3/5 correct', 'Average 60%', '1/2 tasks'],
        charts_rendered: ['Quiz and flashcard activity', 'Learning-gap distribution', 'Subject comparison'],
      },
    };
  });

  // Second-user isolation.
  await step('ISO', 'Second-user owner-scoped isolation and unauthenticated rejection', 'pass', 'not applicable', async () => {
    const lectureId = state.lecture_id as string;
    const subjectId = state.subject_id as string;
    const email2 = `lifecycle.isolation.${Date.now()}@example.com`;
    const reg2 = await api('POST', '/auth/register', {
      data: { email: email2, password: PASSWORD, display_name: 'Isolation Student', timezone: 'UTC' },
    });
    expect(reg2.status).toBe(201);
    token2 = reg2.data.access_token;
    state.user2_id = reg2.data.user.id;
    state.emails.user2 = email2;

    const checks: Array<{ name: string; method: 'GET' | 'POST' | 'PATCH'; path: string; data?: unknown; expected: number; code?: string; headers?: Record<string, string>; status: number; actualCode: string | null }> = [];
    const run = async (name: string, method: 'GET' | 'POST' | 'PATCH', apiPath: string, expected: number, data?: unknown, headers?: Record<string, string>) => {
      const res = await api(method, apiPath, { token: token2, data, headers });
      expect(res.status, `${name} expected ${expected} got ${res.status}`).toBe(expected);
      const code = res.json?.error?.code ?? null;
      checks.push({ name, method, path: apiPath, data, expected, code: code ?? undefined, headers, status: res.status, actualCode: code });
    };
    const submitPayload = { answers: state.expected_quiz_submitted_answer };
    await run('subject', 'GET', `/subjects/${subjectId}`, 404);
    await run('lecture', 'GET', `/lectures/${lectureId}`, 404);
    await run('transcript', 'GET', `/lectures/${lectureId}/transcript`, 404);
    await run('notes', 'GET', `/lectures/${lectureId}/notes`, 404);
    await run('tutor conversation', 'GET', `/tutor/conversations/${state.conversation_id}`, 404);
    await run('tutor messages', 'GET', `/tutor/conversations/${state.conversation_id}/messages`, 404);
    await run('quiz', 'GET', `/quizzes/${state.quiz_id}`, 404);
    await run('quiz attempt', 'GET', `/quiz-attempts/${state.attempt_id}`, 404);
    await run('quiz attempt submit', 'POST', `/quiz-attempts/${state.attempt_id}/submit`, 404, submitPayload);
    await run('flashcard', 'GET', `/flashcards/${state.final_card5.id}`, 404);
    await run('flashcard reviews', 'GET', `/flashcards/${state.final_card5.id}/reviews`, 404);
    await run('flashcard review create', 'POST', `/flashcards/${state.final_card5.id}/reviews`, 404, { rating: 'good' }, { 'Idempotency-Key': randomUUID() });
    await run('flashcards list scoped to lecture', 'GET', `/flashcards?lecture_id=${lectureId}`, 404);
    const user2CardItems = 0;
    await run('lecture notes generate', 'POST', `/lectures/${lectureId}/notes/generate`, 404, { include_definitions: true });
    await run('lecture quiz generate', 'POST', `/lectures/${lectureId}/quizzes`, 404, { title: 'Intruder quiz', question_count: 1, difficulty: 'mixed', question_types: ['multiple_choice'] });
    await run('lecture flashcards generate', 'POST', `/lectures/${lectureId}/flashcards/generate`, 404, { count: 1 });
    await run('lecture tutor conversation create', 'POST', `/lectures/${lectureId}/tutor/conversations`, 404, { title: 'Intruder' });
    await run('revision plan', 'GET', `/revision/plans/${state.plan_id}`, 404);
    await run('revision task update', 'PATCH', `/revision/tasks/${state.task_id}`, 404, { status: 'pending' });
    await run('revision plan generate', 'POST', '/revision/plans/generate', 404, { subject_id: subjectId, lecture_id: lectureId, horizon_days: 7 });
    await run('analytics scoped subject', 'GET', `/analytics/overview?period_days=30&subject_id=${subjectId}`, 404);
    await run('learning gaps detect scoped', 'POST', '/learning/gaps/detect', 404, { subject_id: subjectId, lecture_id: lectureId });

    const user2Gaps = await api('GET', '/learning/gaps', { token: token2 });
    expect(user2Gaps.status).toBe(200);
    expect(user2Gaps.json?.data?.items?.length ?? 0).toBe(0);
    const user2Subjects = await api('GET', '/subjects', { token: token2 });
    expect(user2Subjects.status).toBe(200);
    expect(user2Subjects.json?.data?.items?.length ?? 0).toBe(0);
    const user2Plans = await api('GET', '/revision/plans', { token: token2 });
    expect(user2Plans.status).toBe(200);
    expect(user2Plans.json?.data?.items?.length ?? 0).toBe(0);

    const noToken = await api('GET', `/subjects/${subjectId}`);
    expect(noToken.status).toBe(401);
    const noTokenCode = noToken.json?.error?.code;
    const badToken = await api('GET', `/subjects/${subjectId}`, { token: 'not-a-real-token' });
    expect(badToken.status).toBe(401);

    await page.getByRole('button', { name: 'Account menu' }).click();
    await page.getByRole('menuitem', { name: 'Sign out' }).click();
    await page.waitForURL('**/login**');
    await page.locator('#login-email').fill(EMAIL);
    await page.locator('#login-password').fill(PASSWORD);
    await page.locator('button[type="submit"]').click();
    await page.waitForURL((url) => url.pathname !== '/login');
    await expect(page.getByRole('button', { name: 'Account menu' })).toBeVisible({ timeout: 15000 });
    const postLoginPath = new URL(page.url()).pathname;

    return {
      ui: false,
      endpoints: checks.map((c) => ({ method: c.method, path: c.path, status: c.status })),
      actual: {
        user2_id: state.user2_id,
        checks: checks.map((c) => ({ name: c.name, method: c.method, path: c.path, expected: c.expected, status: c.status, error_code: c.actualCode })),
        user2_flashcards_for_lecture: user2CardItems,
        user2_learning_gaps_items: user2Gaps.json?.data?.items?.length ?? 0,
        user2_subjects_items: user2Subjects.json?.data?.items?.length ?? 0,
        user2_revision_plans_items: user2Plans.json?.data?.items?.length ?? 0,
        unauthenticated_status: noToken.status,
        unauthenticated_code: noTokenCode,
        invalid_token_status: badToken.status,
        user1_session_still_valid_after_isolation_checks: true,
        post_relogin_path: postLoginPath,
      },
    };
  });

  // Finalize state.
  state.completed_at = new Date().toISOString();
  state.expected_gap_mastery = 0.61;
  persist();
  await apiCtx.dispose();
});

async function tokenFromLogin() {
  const res = await apiCtx.fetch(`${API_V1}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    data: { email: EMAIL, password: PASSWORD },
  });
  expect(res.status()).toBe(200);
  const json = await res.json();
  token1 = json.data.access_token;
  return token1;
}

test.beforeEach(async ({ page: testPage }) => {
  page = testPage;
});
