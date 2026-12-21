import { describe, expect, it } from 'vitest';
import type { ErrorCode } from '../types';
import { getErrorBehavior } from './errorMeta';

const ALL_CODES: ErrorCode[] = [
  'OUT_OF_SCOPE',
  'NO_SUCH_FIELD',
  'UNSUPPORTED_FIELD',
  'NOT_ANALYZABLE',
  'NOT_SUPPORTED',
  'INVALID_ARGUMENT',
  'POLICY_DENIED',
  'TIMEOUT',
  'EXECUTION_ERROR',
  'RESOURCE_EXCEEDED',
  'DEPENDENCY_UNAVAILABLE',
];

describe('errorMeta', () => {
  it('defines explicit behavior for all documented error codes', () => {
    for (const code of ALL_CODES) {
      const behavior = getErrorBehavior(code);
      expect(behavior.code).toBe(code);
      expect(behavior.title.length).toBeGreaterThan(0);
      expect(behavior.guidance.length).toBeGreaterThan(0);
    }
  });

  it('marks only the four refuse codes as refuse', () => {
    const refuseCodes = ALL_CODES.filter((c) => getErrorBehavior(c).isRefuse);
    expect(refuseCodes).toEqual([
      'OUT_OF_SCOPE',
      'NO_SUCH_FIELD',
      'UNSUPPORTED_FIELD',
      'NOT_ANALYZABLE',
    ]);
  });

  it('specializes 404 INVALID_ARGUMENT to guide CSV re-upload', () => {
    const behavior = getErrorBehavior('INVALID_ARGUMENT', 404);
    expect(behavior.suggestReupload).toBe(true);
    expect(behavior.title).toContain('重新上传');
  });

  it('describes Agent NOT_SUPPORTED as a capability limit', () => {
    const behavior = getErrorBehavior('NOT_SUPPORTED');
    expect(behavior.title).toContain('暂不支持');
    expect(behavior.isRefuse).toBe(false);
    expect(behavior.retryable).toBe(false);
  });
});
