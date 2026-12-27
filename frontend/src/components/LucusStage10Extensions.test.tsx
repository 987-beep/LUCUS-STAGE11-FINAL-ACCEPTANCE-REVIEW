import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { deriveCompanionState, LucusCompanion } from './LucusCompanion';
import { LucusSystemSafetySection } from './LucusSystemSafetySection';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('Stage 10.2 & 10.4 Frontend Components', () => {
  it('maps all 10 companion states accurately and defaults to sleeping when disabled', () => {
    expect(deriveCompanionState({ enabled: false, paused: false, emergencyStopped: false })).toBe('sleeping');
    expect(deriveCompanionState({ enabled: true, paused: true, emergencyStopped: false })).toBe('sleeping');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: true })).toBe('emergency_stop');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, hasError: true })).toBe('error');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, voiceStatus: 'listening' })).toBe('listening');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, voiceStatus: 'speaking' })).toBe('speaking');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, lifecycleState: 'LOADING' })).toBe('thinking');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, isWorking: true })).toBe('working');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, hasWarning: true })).toBe('warning');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false, recentSuccess: true })).toBe('success');
    expect(deriveCompanionState({ enabled: true, paused: false, emergencyStopped: false })).toBe('idle');
  });

  it('renders LucusCompanion disabled by default and LucusSystemSafetySection controls', () => {
    const compHtml = renderToStaticMarkup(<LucusCompanion />);
    expect(compHtml).toContain('data-testid="lucus-companion"');
    expect(compHtml).toContain('Sleeping');
    expect(compHtml).toContain('Enable');

    const safetyHtml = renderToStaticMarkup(<LucusSystemSafetySection />);
    expect(safetyHtml).toContain('data-testid="lucus-system-safety-section"');
    expect(safetyHtml).toContain('Deterministic Model Fallback Policy');
    expect(safetyHtml).toContain('SQLite Backup &amp; Restore');
    expect(safetyHtml).toContain('Redacted Diagnostics Export');
    expect(safetyHtml).toContain('Create Backup');
    expect(safetyHtml).toContain('Export Redacted Diagnostics');
  });
});
