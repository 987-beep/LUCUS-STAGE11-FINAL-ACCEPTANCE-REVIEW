import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusCapabilitiesSection } from './LucusCapabilitiesSection';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusCapabilitiesSection', () => {
  it('renders unified capability overview, filters, install control, and audit panels', () => {
    const html = renderToStaticMarkup(<LucusCapabilitiesSection />);
    expect(html).toContain('Skills &amp; Plugins (Unified Registry)');
    expect(html).toContain('Total: 0');
    expect(html).toContain('Enabled: 0');
    expect(html).toContain('Disabled: 0');
    expect(html).toContain('Untrusted: 0');
    expect(html).toContain('Failures: 0');
    expect(html).toContain('Search capabilities...');
    expect(html).toContain('Install Archive');
    expect(html).toContain('Recent Audit (0)');
    expect(html).toContain('Execution History (0)');
  });
});
