import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusConnectorHub } from './LucusConnectorHub';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusConnectorHub', () => {
  it('renders Connector Hub overview, DPAPI secret input, and connect action', () => {
    const html = renderToStaticMarkup(<LucusConnectorHub />);
    expect(html).toContain('External Connector Hub (DPAPI Protected)');
    expect(html).toContain('Connect Account');
    expect(html).toContain('Providers: 0');
    expect(html).toContain('Connected: 0');
  });
});
