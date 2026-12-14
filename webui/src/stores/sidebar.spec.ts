import { beforeEach, describe, expect, it } from 'vitest';
import {
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
  SIDEBAR_STORAGE_KEY,
  clampSidebarWidth,
  loadSidebarWidth,
  saveSidebarWidth,
  snapSidebarWidth,
} from './sidebar';

beforeEach(() => {
  localStorage.clear();
});

describe('clampSidebarWidth', () => {
  it('keeps in-range widths untouched', () => {
    expect(clampSidebarWidth(200)).toBe(200);
  });

  it('clamps below the minimum and above the maximum', () => {
    expect(clampSidebarWidth(10)).toBe(SIDEBAR_MIN_WIDTH);
    expect(clampSidebarWidth(9999)).toBe(SIDEBAR_MAX_WIDTH);
  });

  it('falls back to the default for non-numeric input', () => {
    expect(clampSidebarWidth(Number.NaN)).toBe(SIDEBAR_DEFAULT_WIDTH);
    expect(clampSidebarWidth(Number.POSITIVE_INFINITY)).toBe(SIDEBAR_DEFAULT_WIDTH);
  });
});

describe('snapSidebarWidth', () => {
  it('snaps to the fit width inside the threshold', () => {
    expect(snapSidebarWidth(178, 176)).toBe(176);
  });

  it('leaves widths outside the threshold alone', () => {
    expect(snapSidebarWidth(200, 176)).toBe(200);
  });
});

describe('sidebar width persistence', () => {
  it('returns the default when nothing is stored', () => {
    expect(loadSidebarWidth()).toBe(SIDEBAR_DEFAULT_WIDTH);
  });

  it('round-trips a saved width', () => {
    saveSidebarWidth(213.4);
    expect(localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe('213');
    expect(loadSidebarWidth()).toBe(213);
  });

  it('clamps stored values instead of trusting them', () => {
    localStorage.setItem(SIDEBAR_STORAGE_KEY, '9999');
    expect(loadSidebarWidth()).toBe(SIDEBAR_MAX_WIDTH);
    localStorage.setItem(SIDEBAR_STORAGE_KEY, 'noise');
    expect(loadSidebarWidth()).toBe(SIDEBAR_DEFAULT_WIDTH);
  });
});
