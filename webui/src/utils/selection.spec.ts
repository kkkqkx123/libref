import { afterEach, describe, expect, it, vi } from 'vitest';
import { hasActiveTextSelection } from './selection';

function stubSelection(isCollapsed: boolean, text: string): void {
  vi.stubGlobal('window', {
    getSelection: () => ({ isCollapsed, toString: () => text }),
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('hasActiveTextSelection', () => {
  it('is false when there is no selection object', () => {
    vi.stubGlobal('window', { getSelection: () => null });
    expect(hasActiveTextSelection()).toBe(false);
  });

  it('is false for a collapsed selection, so plain row clicks still activate', () => {
    stubSelection(true, '');
    expect(hasActiveTextSelection()).toBe(false);
  });

  it('is false for a collapsed selection that still reports text', () => {
    stubSelection(true, 'copied');
    expect(hasActiveTextSelection()).toBe(false);
  });

  it('is true when the user has selected text, so row clicks stand down', () => {
    stubSelection(false, 'cell text');
    expect(hasActiveTextSelection()).toBe(true);
  });
});
