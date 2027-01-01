import { describe, expect, it } from 'vitest';
import { ApiError } from '@/lib/errors';
import {
  PROCESSING_POLL_TIMING,
  PROCESSING_STATUS_META,
  getProcessingLoadError,
  getProcessingPollDelay,
  getProcessingRetryError,
  getProcessingStageLabel,
  getProcessingStatusMessage,
  getProcessingTimeline,
} from './processing';
import type { LectureProcessingStatus } from '../types';

const statuses: LectureProcessingStatus[] = [
  'awaiting_upload',
  'queued',
  'transcribing',
  'generating_notes',
  'indexing',
  'ready',
  'failed',
];

describe('processing status metadata', () => {
  it('defines human-readable copy for every documented backend state', () => {
    expect(Object.keys(PROCESSING_STATUS_META).sort()).toEqual(
      [...statuses].sort(),
    );
    expect(PROCESSING_STATUS_META.queued.message).toBe(
      'Your recording is waiting to be processed.',
    );
    expect(PROCESSING_STATUS_META.transcribing.message).toBe(
      'Converting your lecture audio into text.',
    );
    expect(PROCESSING_STATUS_META.generating_notes.message).toBe(
      'Preparing your learning materials.',
    );
    expect(PROCESSING_STATUS_META.indexing.message).toBe(
      'Organising lecture content for contextual learning.',
    );
    expect(PROCESSING_STATUS_META.ready.message).toBe(
      'Your lecture is ready.',
    );
    expect(PROCESSING_STATUS_META.failed.message).toBe(
      'Processing could not be completed.',
    );
  });

  it('adapts notes-queue stages without inventing new statuses', () => {
    expect(getProcessingStatusMessage('queued', 'queued_notes')).toBe(
      'Your transcript is saved and notes generation is waiting to be processed.',
    );
    expect(
      getProcessingStatusMessage('queued', 'queued_notes_no_definitions'),
    ).toBe(
      'Your transcript is saved and notes generation is waiting to be processed.',
    );
    expect(getProcessingStatusMessage('queued', 'queued')).toBe(
      'Your recording is waiting to be processed.',
    );
  });

  it('maps known stages to readable labels and preserves unknown stages', () => {
    expect(getProcessingStageLabel('queued', 'queued')).toBe('Queued');
    expect(getProcessingStageLabel('queued_notes', 'queued')).toBe(
      'Waiting to generate notes',
    );
    expect(getProcessingStageLabel('transcribing', 'transcribing')).toBe(
      'Transcribing audio',
    );
    expect(getProcessingStageLabel('notes_complete', 'ready')).toBe(
      'Notes complete',
    );
    expect(getProcessingStageLabel('failed', 'failed')).toBe('Failed');
    expect(getProcessingStageLabel('custom_stage_name', 'queued')).toBe(
      'Custom stage name',
    );
    expect(getProcessingStageLabel(null, 'generating_notes')).toBe(
      'Generating notes',
    );
  });
});

describe('processing timeline', () => {
  it('shows no timeline before audio is uploaded', () => {
    expect(getProcessingTimeline('awaiting_upload', null)).toEqual([]);
  });

  it('shows only reached stages for queued, transcribing and notes generation', () => {
    expect(getProcessingTimeline('queued', 'queued')).toEqual([
      { id: 'queued', label: 'Queued', state: 'current' },
    ]);
    expect(getProcessingTimeline('transcribing', 'transcribing')).toEqual([
      { id: 'queued', label: 'Queued', state: 'complete' },
      { id: 'transcribing', label: 'Transcribing', state: 'current' },
    ]);
    expect(
      getProcessingTimeline('generating_notes', 'generating_notes'),
    ).toEqual([
      { id: 'queued', label: 'Queued', state: 'complete' },
      { id: 'transcribing', label: 'Transcribing', state: 'complete' },
      {
        id: 'generating_notes',
        label: 'Generating notes',
        state: 'current',
      },
    ]);
  });

  it('shows the notes queue stage label when queued_notes is reported', () => {
    expect(getProcessingTimeline('queued', 'queued_notes')).toEqual([
      {
        id: 'queued',
        label: 'Waiting to generate notes',
        state: 'current',
      },
    ]);
  });

  it('supports indexing and ready without inventing percentages or future stages', () => {
    expect(getProcessingTimeline('indexing', 'indexing')).toEqual([
      { id: 'queued', label: 'Queued', state: 'complete' },
      { id: 'transcribing', label: 'Transcribing', state: 'complete' },
      {
        id: 'generating_notes',
        label: 'Generating notes',
        state: 'complete',
      },
      { id: 'indexing', label: 'Indexing lecture content', state: 'current' },
    ]);

    expect(getProcessingTimeline('ready', 'notes_complete')).toEqual([
      { id: 'queued', label: 'Queued', state: 'complete' },
      { id: 'transcribing', label: 'Transcribing', state: 'complete' },
      {
        id: 'generating_notes',
        label: 'Generating notes',
        state: 'complete',
      },
      { id: 'ready', label: 'Ready', state: 'current' },
    ]);
  });

  it('shows only the failed checkpoint for a failed job', () => {
    expect(getProcessingTimeline('failed', 'failed')).toEqual([
      { id: 'failed', label: 'Failed', state: 'failed' },
    ]);
  });
});

describe('bounded processing polling policy', () => {
  const base = {
    status: 'queued' as const,
    successfulPolls: 1,
    requestFailed: false,
    errorStatus: null,
    tabHidden: false,
    hasUploadedAudio: true,
  };

  it('uses a two-and-a-half second initial delay', () => {
    expect(getProcessingPollDelay(base)).toBe(2_500);
    expect(getProcessingPollDelay({ ...base, successfulPolls: 2 })).toBe(
      2_500,
    );
  });

  it('backs off gradually to the configured maximum', () => {
    expect(getProcessingPollDelay({ ...base, successfulPolls: 3 })).toBe(
      6_000,
    );
    expect(getProcessingPollDelay({ ...base, successfulPolls: 5 })).toBe(
      6_000,
    );
    expect(getProcessingPollDelay({ ...base, successfulPolls: 6 })).toBe(
      12_000,
    );
    expect(getProcessingPollDelay({ ...base, successfulPolls: 100 })).toBe(
      PROCESSING_POLL_TIMING.maxDelayMs,
    );
    expect(PROCESSING_POLL_TIMING.initialDelayMs).toBeLessThan(
      PROCESSING_POLL_TIMING.mediumDelayMs,
    );
    expect(PROCESSING_POLL_TIMING.mediumDelayMs).toBeLessThan(
      PROCESSING_POLL_TIMING.maxDelayMs,
    );
  });

  it('polls for every active backend state', () => {
    for (const status of [
      'queued',
      'transcribing',
      'generating_notes',
      'indexing',
    ] as const) {
      expect(getProcessingPollDelay({ ...base, status })).toBe(2_500);
    }
  });

  it('stops polling on ready, failed and awaiting_upload', () => {
    for (const status of ['ready', 'failed', 'awaiting_upload'] as const) {
      expect(getProcessingPollDelay({ ...base, status })).toBe(false);
    }
  });

  it('pauses while the browser tab is hidden', () => {
    expect(getProcessingPollDelay({ ...base, tabHidden: true })).toBe(false);
    expect(
      getProcessingPollDelay({
        ...base,
        status: 'transcribing',
        tabHidden: true,
      }),
    ).toBe(false);
  });

  it('slows down during an API outage and never converts it to failed', () => {
    expect(
      getProcessingPollDelay({
        ...base,
        requestFailed: true,
        errorStatus: 503,
      }),
    ).toBe(12_000);
    expect(
      getProcessingPollDelay({
        ...base,
        requestFailed: true,
        errorStatus: 0,
      }),
    ).toBe(12_000);

    const noData = {
      ...base,
      status: undefined,
      requestFailed: true,
    };
    expect(getProcessingPollDelay(noData)).toBe(12_000);
    expect(
      getProcessingPollDelay({ ...noData, hasUploadedAudio: false }),
    ).toBe(false);
  });

  it('stops after terminal auth or not-found errors and before first data without a fault', () => {
    expect(
      getProcessingPollDelay({
        ...base,
        status: undefined,
        requestFailed: false,
      }),
    ).toBe(false);
    expect(
      getProcessingPollDelay({
        ...base,
        requestFailed: true,
        errorStatus: 404,
      }),
    ).toBe(false);
    expect(
      getProcessingPollDelay({
        ...base,
        requestFailed: true,
        errorStatus: 401,
      }),
    ).toBe(false);
  });
});

describe('processing error messages', () => {
  it.each([
    ['processing_not_retryable', /cannot be retried yet/],
    ['not_found', /not found or is no longer available/],
    ['validation_error', /could not accept this retry request/],
    ['storage_unavailable', /storage is temporarily unavailable/],
    ['network_error', /retry request was interrupted/],
    ['authentication_required', /session could not be verified/],
    ['invalid_token', /session could not be verified/],
    ['auth_unavailable', /could not verify your session/],
    ['internal_error', /server could not start a retry/],
  ])('maps retry error %s to honest feedback', (code, pattern) => {
    const result = getProcessingRetryError(
      new ApiError({
        status: 409,
        code,
        message: 'Raw backend message.',
        requestId: 'req_retry',
      }),
    );

    expect(result.message).toMatch(pattern);
    expect(result.requestId).toBe('req_retry');
  });

  it('does not claim processing failed when status loading has an outage', () => {
    expect(getProcessingLoadError(new ApiError({ status: 0, code: 'network_error', message: 'Network' }))).toMatch(
      /Could not check the latest processing status/,
    );
    expect(getProcessingLoadError(new ApiError({ status: 503, code: 'internal_error', message: 'Server' }))).toMatch(
      /last known state is shown/,
    );
    expect(getProcessingLoadError(new ApiError({ status: 404, code: 'not_found', message: 'Missing' }))).toMatch(
      /not available for this lecture/,
    );
  });
});
