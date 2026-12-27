import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { formatOperationStateLabel, isOperationCancellable, LucusPanel } from './LucusPanel';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusPanel', () => {
  it('renders LucusStatusBar, LucusMemoryPanel, and PttButton', () => {
    const html = renderToStaticMarkup(<LucusPanel />);
    expect(html).toContain('data-testid="lucus-status-bar"');
    expect(html).toContain('data-testid="lucus-conversation-panel"');
    expect(html).toContain('data-testid="lucus-memory-panel"');
    expect(html).toContain('data-testid="lucus-ptt-button"');
    expect(html).toContain('data-testid="lucus-identity-editor"');
    expect(html).toContain('data-testid="lucus-specialists-panel"');
    expect(html).toContain('data-testid="lucus-control-center"');
    expect(html).toContain('Identity &amp; Personality');
    expect(html).toContain('Emergency Stop');
    expect(html).toContain('Push to Talk');
    expect(html).toContain('Save Memory');
  });

  it('formats all 8 operation states and gates cancellation to queued/running', () => {
    expect(formatOperationStateLabel('queued')).toBe('Queued');
    expect(formatOperationStateLabel('running')).toBe('Running');
    expect(formatOperationStateLabel('completed')).toBe('Completed');
    expect(formatOperationStateLabel('failed')).toBe('Failed');
    expect(formatOperationStateLabel('cancellation_requested')).toBe('Cancellation requested');
    expect(formatOperationStateLabel('cancelled')).toBe('Cancelled');
    expect(formatOperationStateLabel('timed_out')).toBe('Timed out');
    expect(formatOperationStateLabel('interrupted')).toBe('Interrupted');

    expect(isOperationCancellable({ state: 'queued', cancellable: true })).toBe(true);
    expect(isOperationCancellable({ state: 'running', cancellable: true })).toBe(true);
    expect(isOperationCancellable({ state: 'cancellation_requested', cancellable: false })).toBe(false);
    expect(isOperationCancellable({ state: 'completed', cancellable: false })).toBe(false);
    expect(isOperationCancellable({ state: 'interrupted', cancellable: false })).toBe(false);
  });
});
