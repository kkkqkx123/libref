import { describe, expect, it } from 'vitest';
import { readNumber } from './query';

describe('readNumber', () => {
  it('falls back when the parameter is absent or blank', () => {
    expect(readNumber(undefined, 20)).toBe(20);
    expect(readNumber('', 20)).toBe(20);
    expect(readNumber('   ', 20)).toBe(20);
    expect(readNumber([null], 20)).toBe(20);
  });

  it('falls back for non-numeric values', () => {
    expect(readNumber('abc', 5)).toBe(5);
    expect(readNumber('1x', 5)).toBe(5);
  });

  it('parses explicit numbers, including zero', () => {
    expect(readNumber('0', 20)).toBe(0);
    expect(readNumber('42', 20)).toBe(42);
    expect(readNumber('-3', 20)).toBe(-3);
    expect(readNumber(' 7 ', 20)).toBe(7);
    expect(readNumber(['7', '9'], 20)).toBe(7);
  });
});
