import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusPCControlWorkspace } from './LucusPCControlWorkspace';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusPCControlWorkspace', () => {
  it('renders PC Intelligence window selector, operation picker, and plan builder', () => {
    const html = renderToStaticMarkup(<LucusPCControlWorkspace />);
    expect(html).toContain('PC Intelligence &amp; Action Planner');
    expect(html).toContain('Refresh Windows');
    expect(html).toContain('Build Plan');
    expect(html).toContain('click (Level 1)');
    expect(html).toContain('send_text (Level 2)');
  });
});
