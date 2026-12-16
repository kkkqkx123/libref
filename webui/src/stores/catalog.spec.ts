import { describe, expect, it } from 'vitest';
import { ecosystemOptions } from './catalog';

describe('ecosystemOptions', () => {
  it('returns distinct ecosystems in sorted order', () => {
    expect(
      ecosystemOptions([
        { ecosystem: 'pypi' },
        { ecosystem: 'npm' },
        { ecosystem: 'pypi' },
      ]),
    ).toEqual(['npm', 'pypi']);
  });

  it('skips empty and missing ecosystems', () => {
    expect(ecosystemOptions([{ ecosystem: ' npm ' }, { ecosystem: '' }, {}])).toEqual(['npm']);
  });
});
