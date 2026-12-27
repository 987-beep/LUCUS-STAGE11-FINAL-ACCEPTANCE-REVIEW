import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { LucusVoiceConversationSection } from './LucusVoiceConversationSection';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

describe('LucusVoiceConversationSection', () => {
  it('renders ASR/TTS status, editable transcript, and explicit send/cancel controls', () => {
    const html = renderToStaticMarkup(<LucusVoiceConversationSection />);
    expect(html).toContain('Local Voice Conversation (Qwen3-ASR)');
    expect(html).toContain('TTS: Unavailable (local only)');
    expect(html).toContain('Editable transcript');
    expect(html).toContain('Send Transcript');
    expect(html).toContain('Cancel');
    expect(html).toContain('Upload Audio');
  });
});
