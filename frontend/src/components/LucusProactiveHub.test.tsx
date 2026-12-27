import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusProactiveHub } from './LucusProactiveHub';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusProactiveHub', () => {
  it('renders Proactive Intelligence overview, disabled default, and schedule form', () => {
    const html = renderToStaticMarkup(<LucusProactiveHub />);
    expect(html).toContain('Proactive Intelligence &amp; Scheduler');
    expect(html).toContain('Profile: disabled');
    expect(html).toContain('Enable Monitoring');
    expect(html).toContain('Add Schedule');
    expect(html).toContain('task_reminder');
  });
});
