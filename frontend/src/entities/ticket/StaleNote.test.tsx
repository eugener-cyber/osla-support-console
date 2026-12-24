import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { STALE_AFTER_MS, useStale } from './StaleNote';

describe('useStale (#265)', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-24T10:00:00Z'));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it('свежие данные — не устарели, через 5 минут — устарели', () => {
    const at = Date.now();
    const { result } = renderHook(() => useStale(at));
    expect(result.current).toBe(false);

    act(() => {
      vi.advanceTimersByTime(STALE_AFTER_MS);
    });
    expect(result.current).toBe(true);
  });

  it('пока ответа нет — не устарели', () => {
    const { result } = renderHook(() => useStale(undefined));
    expect(result.current).toBe(false);
  });
});
