import { describe, expect, it } from 'vitest';
import { lectureIdFromTopicKey } from './learningGaps';

describe('lectureIdFromTopicKey', () => {
  it('converts a valid 32-character hexadecimal lecture ID to standard UUID groups', () => {
    expect(
      lectureIdFromTopicKey('lecture:4ee5be7a29c24a779bbdf989e74eb6eb'),
    ).toBe('4ee5be7a-29c2-4a77-9bbd-f989e74eb6eb');
  });

  it('accepts uppercase hexadecimal characters', () => {
    expect(
      lectureIdFromTopicKey('lecture:4EE5BE7A29C24A779BBDF989E74EB6EB'),
    ).toBe('4ee5be7a-29c2-4a77-9bbd-f989e74eb6eb');
  });

  it('preserves an already formatted standard UUID', () => {
    expect(
      lectureIdFromTopicKey('lecture:22222222-2222-4222-8222-222222222222'),
    ).toBe('22222222-2222-4222-8222-222222222222');
  });

  it('returns null for unsupported topic keys', () => {
    expect(lectureIdFromTopicKey('topic-insufficient')).toBeNull();
    expect(lectureIdFromTopicKey('lecture:abc')).toBeNull();
    expect(lectureIdFromTopicKey('topic:22222222222242228222222222222222')).toBeNull();
    expect(lectureIdFromTopicKey('')).toBeNull();
  });

  it('returns null for missing or malformed lecture identifiers', () => {
    expect(lectureIdFromTopicKey('lecture:')).toBeNull();
    expect(lectureIdFromTopicKey('lecture:2222222222224222822222222222222')).toBeNull();
    expect(lectureIdFromTopicKey('lecture:222222222222422282222222222222222')).toBeNull();
    expect(lectureIdFromTopicKey('lecture:2222222222224222822222222222222g')).toBeNull();
    expect(
      lectureIdFromTopicKey('lecture:22222222-2222-4222-8222-222222222222-undefined'),
    ).toBeNull();
    expect(
      lectureIdFromTopicKey('lecture:22222222222242228222222222222222-undefined'),
    ).toBeNull();
  });
});
