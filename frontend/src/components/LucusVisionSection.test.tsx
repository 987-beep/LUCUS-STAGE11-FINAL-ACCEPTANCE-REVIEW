import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusVisionSection } from './LucusVisionSection';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusVisionSection', () => {
  it('renders local-only vision status, monitor selector, upload control, and prompt box', () => {
    const html = renderToStaticMarkup(<LucusVisionSection />);
    expect(html).toContain('Local Vision &amp; Screen Understanding');
    expect(html).toContain('Local-only');
    expect(html).toContain('Upload Image');
    expect(html).toContain('Analyze Image');
    expect(html).toContain('Describe what is visible on my screen.');
  });
});
