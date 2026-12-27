import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { apiFetch } from '../lib/api';
import { resetEmergencyStop, triggerEmergencyStop } from '../lib/lucus-api';
import { LucusPanel } from './LucusPanel';
import { LucusGlobalDashboard } from './LucusGlobalDashboard';
import { LucusGlobalEmergencyBar } from './LucusGlobalEmergencyBar';
import { LucusWorkspaceShell } from './LucusWorkspaceShell';

vi.mock('../lib/api', () => ({
  apiFetch: vi.fn(),
}));

const mockedApiFetch = vi.mocked(apiFetch);

describe('Stage 10.1 Unified Desktop Workspace', () => {
  beforeEach(() => {
    mockedApiFetch.mockReset();
  });
  it('renders workspace shell, persistent global status bar, and all 6 hubs in navigation', () => {
    const html = renderToStaticMarkup(<LucusPanel />);
    expect(html).toContain('data-testid="lucus-workspace-shell"');
    expect(html).toContain('data-testid="lucus-global-status-bar"');
    expect(html).toContain('data-testid="global-emergency-stop-btn"');
    expect(html).toContain('data-testid="lucus-global-dashboard"');

    // Navigation entries for Dashboard + all 6 hubs + Memory/Identity
    const expectedTabs = [
      'dashboard',
      'voice',
      'vision',
      'memory',
      'agents',
      'automation',
      'connectors',
      'proactive',
    ];
    for (const id of expectedTabs) {
      expect(html).toContain(`data-testid="workspace-nav-${id}"`);
      expect(html).toContain(`data-testid="workspace-tabpanel-${id}"`);
    }

    // Active tab defaults to dashboard (aria-selected="true") and inactive panels are hidden
    expect(html).toContain('id="lucus-tab-dashboard" role="tab" type="button" aria-selected="true"');
    expect(html).toContain('id="lucus-tab-proactive" role="tab" type="button" aria-selected="false"');

    // Each existing hub appears exactly once (no duplicate mounting)
    expect(html.match(/aria-label="Proactive Intelligence Hub"/g)?.length).toBe(1);
    expect(html.match(/External Connector Hub \(DPAPI Protected\)/g)?.length).toBe(1);
  });

  it('keeps global status bar & EmergencyStop visible when another tab is active', () => {
    const html = renderToStaticMarkup(
      <LucusWorkspaceShell
        initialTab="connectors"
        tabs={[
          { id: 'dashboard', label: 'Dashboard', description: 'Home', content: <div>HomeContent</div> },
          { id: 'connectors', label: 'Connectors', description: 'Accounts', content: <div>ConnectorsContent</div> },
        ]}
      />,
    );
    expect(html).toContain('data-testid="lucus-global-status-bar"');
    expect(html).toContain('data-testid="global-emergency-stop-btn"');
    expect(html).toContain('id="lucus-tab-connectors" role="tab" type="button" aria-selected="true"');
    expect(html).toContain('id="lucus-tab-dashboard" role="tab" type="button" aria-selected="false"');
  });

  it('renders honest loading/unavailable states on LucusGlobalDashboard and LucusGlobalEmergencyBar', () => {
    const dashHtml = renderToStaticMarkup(<LucusGlobalDashboard onNavigate={() => {}} />);
    expect(dashHtml).toContain('System Overview');
    expect(dashHtml).toContain('Model &amp; Resources');
    expect(dashHtml).toContain('Agents &amp; Capabilities');
    expect(dashHtml).toContain('Memory &amp; Projects');
    expect(dashHtml).toContain('Voice &amp; Speech');
    expect(dashHtml).toContain('Vision &amp; OCR');
    expect(dashHtml).toContain('Connector Ecosystem');
    expect(dashHtml).toContain('Proactive Intelligence');
    expect(dashHtml).toContain('PC Automation &amp; Safety');
    expect(dashHtml).toContain('Loading...');

    const barHtml = renderToStaticMarkup(<LucusGlobalEmergencyBar />);
    expect(barHtml).toContain('System: Checking...');
    expect(barHtml).toContain('EmergencyStop: Checking...');
    expect(barHtml).toContain('Emergency Stop');
    expect(barHtml).toContain('Reset Stop');
  });

  it('invokes trusted backend EmergencyStop and Reset endpoints and surfaces errors on failure', async () => {
    mockedApiFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ emergencyStop: true }),
    } as Response);
    const stopRes = await triggerEmergencyStop();
    expect(stopRes.emergencyStop).toBe(true);
    expect(mockedApiFetch).toHaveBeenCalledWith('/v1/lucus/pc/emergency-stop', { method: 'POST' });

    mockedApiFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ emergencyStop: false }),
    } as Response);
    const resetRes = await resetEmergencyStop();
    expect(resetRes.emergencyStop).toBe(false);
    expect(mockedApiFetch).toHaveBeenCalledWith('/v1/lucus/pc/reset', { method: 'POST' });

    mockedApiFetch.mockResolvedValueOnce({ ok: false, status: 500 } as Response);
    await expect(triggerEmergencyStop()).rejects.toThrow('Failed to trigger emergency stop');

    mockedApiFetch.mockResolvedValueOnce({ ok: false, status: 500 } as Response);
    await expect(resetEmergencyStop()).rejects.toThrow('Failed to reset emergency stop');
  });
});
