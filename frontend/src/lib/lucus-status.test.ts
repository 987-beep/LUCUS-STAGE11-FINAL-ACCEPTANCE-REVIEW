import { describe, expect, it } from 'vitest';
import { formatRamStatus, isInsufficientMemoryError } from './lucus-status';

describe('lucus-status helpers', () => {
  it('formats available RAM in GB', () => {
    expect(formatRamStatus(8192)).toBe('8.0 GB free');
    expect(formatRamStatus(-1)).toBe('RAM: unknown');
  });

  it('detects insufficient memory errors', () => {
    expect(isInsufficientMemoryError('Insufficient RAM for qwen2.5:1.5b')).toBe(true);
    expect(isInsufficientMemoryError('Connection refused')).toBe(false);
    expect(isInsufficientMemoryError(null)).toBe(false);
  });
});
