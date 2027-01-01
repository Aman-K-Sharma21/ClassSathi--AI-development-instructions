import { test, expect, request as playwrightRequest, type APIRequestContext, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const LIFECYCLE_DIR = process.env.LIFECYCLE_DIR ?? 'C:/Users/AmanPC/AppData/Local/Temp/classsathi-lifecycle-17a5';
const REPORT_DIR = path.join(LIFECYCLE_DIR, 'reports');
const SCREEN_DIR = path.join(LIFECYCLE_DIR, 'screenshots');
const WAV_PATH = path.join(LIFECYCLE_DIR, 'lifecycle.wav');
const API_V1 = `${process.env.E2E_API_BASE_URL ?? 'http://127.0.0.1:8001'}/api/v1`;

const seed = JSON.parse(fs.readFileSync(path.join(REPORT_DIR, 'errors-seed.json'), 'utf8'));
const NEW_LECTURE_TITLE = 'Unconfigured Transcription Lecture';

const steps: Array<Record<string, any>> = [];
const state: Record<string, any> = {
  error_environment: 'transcription=unconfigured, ai=unconfigured, external providers disabled, max retries=0',
  seed_user_id: seed.user_id,
  seed_subject_id: seed.subject_id,
  seed_lecture_id: seed.lecture_id,
};

let page: Page;
let apiCtx: APIRequestContext;
let token = '';

function persist() {
  fs.mkdirSync(REPORT_DIR, { recursive: true });
  fs.writeFileSync(path.join(REPORT_DIR, 'errors-state.json'), JSON.stringify(state, null, 2));
  fs.writeFileSync(path.join(REPORT_DIR, 'errors-steps.json'), JSON.stringify(steps, null, 2));
}

async function api(
  method: 'GET' | 'POST',
  apiPath: string,
  options: { token?: string; data?: unknown } = {},
) {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  const response = await apiCtx.fetch(`${API_V1}${apiPath}`, {
    method,
    headers,
    data: options.data as any,
  });
  const text = await response.text();
  let json: any = null;
  try {
    json = text ? JSON.parse(text) : null;
  } catch {
    json = null;
  }
  return { status: response.status(), json, text, data: json?.data };
}

async function shot(name: string) {
  fs.mkdirSync(SCREEN_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SCREEN_DIR, `${name}.png`), fullPage: true });
}

async function step(id: string, name: string, fn: () => Promise<Record<string, any>>) {
  try {
    const details = await fn();
    steps.push({ id, name, status: 'pass', ...details });
    persist();
  } catch (error) {
    steps.push({ id, name, status: 'fail', error: String(error) });
    persist();
    throw error;
  }
}

async function pollProcessing(lectureId: string, timeoutMs = 30000) {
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

test('ClassSathi error and failure handling with unconfigured providers (Phase 17A.5)', async () => {
  test.setTimeout(300000);
  apiCtx = await playwrightRequest.newContext();
  state.error_base_url = API_V1;

  await step('E0', 'Service health and login on error-test environment', async () => {
    const health = await api('GET', '/health');
    expect(health.status).toBe(200);
    await page.goto('/login');
    await page.locator('#login-email').fill(seed.email);
    await page.locator('#login-password').fill(seed.password);
    await page.locator('button[type="submit"]').click();
    await page.waitForURL('**/dashboard');
    await expect(page.getByText('Welcome, Error Test User')).toBeVisible();
    const login = await api('POST', '/auth/login', { data: { email: seed.email, password: seed.password } });
    expect(login.status).toBe(200);
    token = login.data.access_token;
    return {
      ui: true,
      provider: 'not applicable',
      endpoints: [
        { method: 'GET', path: '/health', status: 200 },
        { method: 'POST', path: '/auth/login', status: 200 },
      ],
      actual: { logged_in: true, configured_transcription_provider: 'unconfigured', configured_ai_provider: 'unconfigured' },
    };
  });

  await step('E1', 'Unconfigured AI provider errors on ready lecture (quiz, flashcards, tutor)', async () => {
    const lectureId = seed.lecture_id as string;
    const subjectId = seed.subject_id as string;
    await page.goto(`/lectures/${lectureId}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText('Photosynthesis is the process by which green plants use sunlight, water, and carbon dioxide to produce glucose and oxygen.').first()).toBeVisible({ timeout: 15000 });
    await shot('error-01-ready-workspace');

    // Quiz generation.
    await page.goto(`/quizzes/generate?lectureId=${lectureId}`);
    await page.waitForLoadState('networkidle');
    await page.locator('#quiz-title').fill('Unavailable Provider Quiz');
    await page.locator('#quiz-count').fill('5');
    const quizWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/quizzes`),
    );
    await page.getByRole('button', { name: 'Generate quiz' }).click();
    const quizRes = await quizWait;
    expect(quizRes.status()).toBe(503);
    const quizJson = await quizRes.json();
    expect(quizJson.error.code).toBe('provider_unavailable');
    await expect(page.getByText('The AI provider is temporarily unavailable. Please try again later.')).toBeVisible();
    await shot('error-02-quiz-provider-unavailable');
    const quizzes = await api('GET', '/quizzes?limit=20&offset=0', { token });
    expect(quizzes.status).toBe(200);
    expect((quizzes.json?.data?.items ?? []).length).toBe(0);

    // Flashcard generation.
    await page.goto(`/lectures/${lectureId}`);
    await page.waitForLoadState('networkidle');
    await page.locator('#flashcard-count').selectOption('5');
    const cardWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/flashcards/generate`),
    );
    await page.getByRole('button', { name: 'Generate flashcards' }).click();
    const cardRes = await cardWait;
    expect(cardRes.status()).toBe(503);
    const cardJson = await cardRes.json();
    expect(cardJson.error.code).toBe('provider_unavailable');
    await expect(page.getByText('The AI provider is temporarily unavailable.')).toBeVisible();
    await shot('error-03-flashcards-provider-unavailable');
    const cards = await api('GET', `/flashcards?lecture_id=${lectureId}&limit=100&offset=0`, { token });
    expect(cards.status).toBe(200);
    expect((cards.json?.data?.items ?? []).length).toBe(0);

    // Tutor message.
    await page.goto('/tutor');
    await page.waitForLoadState('networkidle');
    await page.locator('#tutor-subject').selectOption(subjectId);
    await expect(page.locator('#tutor-lecture')).toBeEnabled();
    await page.locator('#tutor-lecture').selectOption(lectureId);
    const convWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && /\/lectures\/[^/]+\/tutor\/conversations$/.test(new URL(r.url()).pathname),
    );
    await page.getByRole('button', { name: 'New conversation' }).click();
    const convRes = await convWait;
    expect(convRes.status()).toBe(201);
    const conversationId = (await convRes.json()).data.id;
    state.error_conversation_id = conversationId;
    await page.waitForURL((url) => url.searchParams.get('conversationId') === conversationId);
    await page.getByLabel('Ask a question').fill('What is photosynthesis?');
    const msgWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/tutor/conversations/${conversationId}/messages`),
    );
    await page.getByRole('button', { name: 'Send' }).click();
    const msgRes = await msgWait;
    expect(msgRes.status()).toBe(503);
    const msgJson = await msgRes.json();
    expect(msgJson.error.code).toBe('provider_unavailable');
    await expect(page.getByText('The AI provider is temporarily unavailable.').first()).toBeVisible();
    await shot('error-04-tutor-provider-unavailable');
    const msgs = await api('GET', `/tutor/conversations/${conversationId}/messages?limit=50&offset=0`, { token });
    expect(msgs.status).toBe(200);
    const messageItems = msgs.json?.data?.items ?? [];
    expect(messageItems.some((m: any) => m.role === 'assistant')).toBe(false);
    expect(JSON.stringify(messageItems)).not.toContain('Photosynthesis is the process by which green plants use sunlight');

    return {
      ui: true,
      provider: 'real unconfigured provider resolution (AI_PROVIDER=unconfigured); no external call and no test shim',
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/quizzes`, status: 503 },
        { method: 'GET', path: '/quizzes', status: 200 },
        { method: 'POST', path: `/lectures/${lectureId}/flashcards/generate`, status: 503 },
        { method: 'GET', path: '/flashcards?lecture_id=...', status: 200 },
        { method: 'POST', path: `/lectures/${lectureId}/tutor/conversations`, status: 201 },
        { method: 'POST', path: `/tutor/conversations/${conversationId}/messages`, status: 503 },
        { method: 'GET', path: `/tutor/conversations/${conversationId}/messages`, status: 200 },
      ],
      actual: {
        quiz_generate: { status: 503, code: 'provider_unavailable', ui_error_shown: true, persisted_quizzes: 0 },
        flashcard_generate: { status: 503, code: 'provider_unavailable', ui_error_shown: true, persisted_flashcards: 0 },
        tutor_message: {
          status: 503,
          code: 'provider_unavailable',
          ui_error_shown: true,
          persisted_messages_after_failure: messageItems.length,
          assistant_message_persisted: false,
          conversation_id: conversationId,
        },
      },
    };
  });

  await step('E2', 'Notes regeneration accepted then worker fails at unconfigured AI stage', async () => {
    const lectureId = seed.lecture_id as string;
    await page.goto(`/lectures/${lectureId}`);
    await page.waitForLoadState('networkidle');
    const genWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${lectureId}/notes/generate`),
    );
    await page.getByRole('button', { name: 'Generate new version' }).first().click();
    const genRes = await genWait;
    expect(genRes.status()).toBe(202);
    const genJson = await genRes.json();
    expect(genJson.data.status).toBe('queued');
    const { observed, last } = await pollProcessing(lectureId);
    expect(last.processing_status).toBe('failed');
    expect(last.error?.code).toBe('processing_failed');
    await expect(page.getByText('Lecture processing failed.').first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Notes generation finished. A new note version was returned by the server and is open below.')).toHaveCount(0);
    await shot('error-05-notes-generation-failed');
    const notes = await api('GET', `/lectures/${lectureId}/notes?limit=20&offset=0`, { token });
    expect(notes.status).toBe(200);
    expect(notes.json.data.items.length).toBe(1);
    state.notes_failure_observed = observed;
    return {
      ui: true,
      provider: 'real unconfigured provider resolution in worker (AI_PROVIDER=unconfigured); no external call',
      endpoints: [
        { method: 'POST', path: `/lectures/${lectureId}/notes/generate`, status: 202 },
        { method: 'GET', path: `/lectures/${lectureId}/processing`, status: 200 },
        { method: 'GET', path: `/lectures/${lectureId}/notes`, status: 200 },
      ],
      actual: {
        generate_accepted_status: 202,
        generate_response_status: genJson.data.status,
        observed_processing_statuses: observed,
        terminal_processing_status: last.processing_status,
        processing_stage: last.processing_stage,
        processing_error_response: last.error,
        ui_shows_processing_failed: true,
        ui_fabricated_notes_success: false,
        persisted_note_versions: notes.json.data.items.length,
        note_versions_unchanged: notes.json.data.items.length === 1,
      },
    };
  });

  let newLectureId = '';
  await step('E3', 'Transcription failure, transcript not ready and source-not-ready errors', async () => {
    const subjectId = seed.subject_id as string;
    await page.goto(`/subjects/${subjectId}/lectures`);
    await page.waitForLoadState('networkidle');
    await page.getByRole('button', { name: 'Add lecture' }).click();
    const dialog = page.getByRole('dialog');
    await dialog.locator('#lecture-title').fill(NEW_LECTURE_TITLE);
    const createWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/subjects/${subjectId}/lectures`),
    );
    await dialog.getByRole('button', { name: 'Create lecture' }).click();
    const createRes = await createWait;
    expect(createRes.status()).toBe(201);
    newLectureId = (await createRes.json()).data.id;
    state.new_lecture_id = newLectureId;
    await page.getByRole('link', { name: new RegExp(NEW_LECTURE_TITLE) }).first().click();
    await page.waitForURL(`**/lectures/${newLectureId}`);

    await page.locator('#lecture-audio-language').selectOption('en');
    await page.locator('#lecture-audio-file').setInputFiles(WAV_PATH);
    const uploadWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${newLectureId}/audio`),
    );
    await page.getByRole('button', { name: 'Upload recording' }).click();
    const uploadRes = await uploadWait;
    expect(uploadRes.status()).toBe(202);
    await expect(page.getByText('Recording accepted').first()).toBeVisible();

    const { observed, last } = await pollProcessing(newLectureId);
    expect(last.processing_status).toBe('failed');
    expect(last.error?.code).toBe('processing_failed');
    await expect(page.getByText('Lecture processing failed.').first()).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Transcript unavailable').first()).toBeVisible();
    await expect(page.getByText('Processing failed for this recording').first()).toBeVisible();
    await shot('error-06-transcription-failed');

    const transcript = await api('GET', `/lectures/${newLectureId}/transcript`, { token });
    // A lecture that never produced a transcript returns 404 not_found (transcript not found)
    // rather than the 409 processing_not_complete used when a transcript exists but is not ready.
    expect(transcript.status).toBe(404);
    expect(transcript.json?.error?.code).toBe('not_found');
    const notesGenerate = await api('POST', `/lectures/${newLectureId}/notes/generate`, {
      token,
      data: { include_definitions: true },
    });
    expect(notesGenerate.status).toBe(409);
    const quizGenerateApi = await api('POST', `/lectures/${newLectureId}/quizzes`, {
      token,
      data: { title: 'Not Ready Quiz', question_count: 1, difficulty: 'mixed', question_types: ['multiple_choice'] },
    });
    expect(quizGenerateApi.status).toBe(409);
    const cardGenerateApi = await api('POST', `/lectures/${newLectureId}/flashcards/generate`, {
      token,
      data: { count: 1 },
    });
    expect(cardGenerateApi.status).toBe(409);

    // Notes UI: generation is disabled for a failed lecture.
    await page.goto(`/lectures/${newLectureId}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByRole('button', { name: /Generate notes/i }).first()).toBeDisabled();
    await shot('error-07-notes-disabled-not-ready');

    // Quiz generation UI: honest 409 message.
    await page.goto(`/quizzes/generate?lectureId=${newLectureId}`);
    await page.waitForLoadState('networkidle');
    await page.locator('#quiz-title').fill('Not Ready Quiz');
    await page.locator('#quiz-count').fill('3');
    const quizUiWait = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().includes(`/lectures/${newLectureId}/quizzes`),
    );
    await page.getByRole('button', { name: 'Generate quiz' }).click();
    const quizUiRes = await quizUiWait;
    const quizUiStatus = quizUiRes.status();
    expect(quizUiStatus).toBe(409);
    await expect(page.getByText('A ready lecture transcript is required before a quiz can be generated.')).toBeVisible();
    await shot('error-08-quiz-source-not-ready');

    // Flashcard generation UI: disabled while the lecture transcript is not ready,
    // with an honest helper message and no fabricated success.
    await page.goto(`/lectures/${newLectureId}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByRole('button', { name: 'Generate flashcards' })).toBeDisabled();
    await expect(page.getByText('The lecture transcript must be ready before generating flashcards.')).toBeVisible();
    await expect(page.getByText('Flashcards generated successfully.')).toHaveCount(0);
    await shot('error-09-flashcards-disabled-not-ready');

    return {
      ui: true,
      provider: 'real unconfigured transcription provider in worker (TRANSCRIPTION_PROVIDER=unconfigured, max retries=0); no external call',
      endpoints: [
        { method: 'POST', path: `/subjects/${subjectId}/lectures`, status: 201 },
        { method: 'POST', path: `/lectures/${newLectureId}/audio`, status: 202 },
        { method: 'GET', path: `/lectures/${newLectureId}/processing`, status: 200 },
        { method: 'GET', path: `/lectures/${newLectureId}/transcript`, status: 404 },
        { method: 'POST', path: `/lectures/${newLectureId}/notes/generate`, status: 409 },
        { method: 'POST', path: `/lectures/${newLectureId}/quizzes`, status: 409 },
        { method: 'POST', path: `/lectures/${newLectureId}/flashcards/generate`, status: 409 },
        { method: 'POST', path: `/lectures/${newLectureId}/quizzes (UI trigger)`, status: quizUiStatus },
      ],
      actual: {
        new_lecture_id: newLectureId,
        observed_processing_statuses: observed,
        terminal_processing_status: last.processing_status,
        processing_stage: last.processing_stage,
        processing_attempts: last.processing_attempt,
        processing_error_response: last.error,
        ui_shows_processing_failed: true,
        ui_shows_transcript_unavailable: true,
        ui_notes_generate_disabled: true,
        transcript_error_code: transcript.json?.error?.code,
        notes_generate_error_code: notesGenerate.json?.error?.code,
        quiz_generate_error_code: quizGenerateApi.json?.error?.code,
        flashcard_generate_error_code: cardGenerateApi.json?.error?.code,
        quiz_ui_status: quizUiStatus,
        quiz_ui_error_code: quizGenerateApi.json?.error?.code,
        quiz_ui_honest_message: true,
        flashcard_generate_button_disabled_not_ready: true,
        flashcard_ui_honest_message: 'The lecture transcript must be ready before generating flashcards.',
        flashcard_ui_fabricated_success: false,
      },
    };
  });

  await step('E4', 'Unauthenticated and unauthorized access rejected', async () => {
    const subjectId = seed.subject_id as string;
    const lectureId = seed.lecture_id as string;
    const noTokenSubject = await api('GET', `/subjects/${subjectId}`);
    expect(noTokenSubject.status).toBe(401);
    const noTokenLecture = await api('GET', `/lectures/${lectureId}`);
    expect(noTokenLecture.status).toBe(401);
    const badToken = await api('GET', `/subjects/${subjectId}`, { token: 'invalid-token' });
    expect(badToken.status).toBe(401);
    const noTokenTranscript = await api('GET', `/lectures/${lectureId}/transcript`);
    expect(noTokenTranscript.status).toBe(401);
    return {
      ui: false,
      provider: 'not applicable',
      endpoints: [
        { method: 'GET', path: `/subjects/${subjectId}`, status: 401 },
        { method: 'GET', path: `/lectures/${lectureId}`, status: 401 },
        { method: 'GET', path: `/lectures/${lectureId}/transcript`, status: 401 },
      ],
      actual: {
        no_token_subject: { status: noTokenSubject.status, code: noTokenSubject.json?.error?.code },
        no_token_lecture: { status: noTokenLecture.status, code: noTokenLecture.json?.error?.code },
        no_token_transcript: { status: noTokenTranscript.status, code: noTokenTranscript.json?.error?.code },
        invalid_token: { status: badToken.status, code: badToken.json?.error?.code },
      },
    };
  });

  state.completed_at = new Date().toISOString();
  state.required_errors_covered = {
    unconfigured_provider: 'E1 (AI 503 UI), E2 (worker notes failure), E3 (worker transcription failure)',
    transcript_not_ready: 'E3 (409 transcript and source errors + UI messages)',
    invalid_quiz_submission: 'Main lifecycle spec F (422 validation_error)',
    duplicate_quiz_submission: 'Main lifecycle spec F (200 idempotent identical, 409 different)',
    invalid_flashcard_rating: 'Main lifecycle spec G (422 validation_error)',
    unauthorized_resource_access: 'E4 (401) and main lifecycle spec ISO (404 second user)',
    failed_worker_processing: 'E2 and E3 (failed status persisted and shown in UI)',
  };
  persist();
  await apiCtx.dispose();
});

test.beforeEach(async ({ page: testPage }) => {
  page = testPage;
});
