import { useCallback, useEffect, useState } from 'react';
import {
  fetchLucusCapabilities,
  fetchLucusConnectorAccounts,
  fetchLucusDiagnostics,
  fetchLucusMemories,
  fetchLucusProactiveStatus,
  fetchLucusProjects,
  fetchLucusSpecialists,
  fetchLucusStatus,
  fetchLucusTasks,
  fetchLucusVisionStatus,
  fetchLucusVoiceStatus,
  type LucusDiagnostics,
  type LucusProactiveStatus,
  type LucusVisionStatus,
} from '../lib/lucus-api';
import { formatRamStatus, type LucusSystemStatus } from '../lib/lucus-status';

export type LucusWorkspaceTabId =
  | 'dashboard'
  | 'voice'
  | 'vision'
  | 'memory'
  | 'agents'
  | 'automation'
  | 'connectors'
  | 'proactive';

interface DashboardSnapshot {
  status: LucusSystemStatus | null;
  diagnostics: LucusDiagnostics | null;
  specialistsEnabled: number | null;
  specialistsTotal: number | null;
  capabilitiesCount: number | null;
  memoryCount: number | null;
  projectsCount: number | null;
  tasksCount: number | null;
  voiceAvailable: boolean | null;
  vision: LucusVisionStatus | null;
  connectorsCount: number | null;
  proactive: LucusProactiveStatus | null;
}

export interface LucusGlobalDashboardProps {
  onNavigate: (tab: LucusWorkspaceTabId) => void;
}

export function LucusGlobalDashboard({ onNavigate }: LucusGlobalDashboardProps) {
  const [data, setData] = useState<DashboardSnapshot>({
    status: null,
    diagnostics: null,
    specialistsEnabled: null,
    specialistsTotal: null,
    capabilitiesCount: null,
    memoryCount: null,
    projectsCount: null,
    tasksCount: null,
    voiceAvailable: null,
    vision: null,
    connectorsCount: null,
    proactive: null,
  });
  const [loading, setLoading] = useState(true);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    const [
      st,
      diag,
      specs,
      caps,
      mems,
      projs,
      tasks,
      voice,
      vision,
      conns,
      proactive,
    ] = await Promise.allSettled([
      fetchLucusStatus(),
      fetchLucusDiagnostics(),
      fetchLucusSpecialists(),
      fetchLucusCapabilities(),
      fetchLucusMemories(),
      fetchLucusProjects(),
      fetchLucusTasks(),
      fetchLucusVoiceStatus(),
      fetchLucusVisionStatus(),
      fetchLucusConnectorAccounts(),
      fetchLucusProactiveStatus(),
    ]);

    setData({
      status: st.status === 'fulfilled' ? st.value : null,
      diagnostics: diag.status === 'fulfilled' ? diag.value : null,
      specialistsEnabled:
        specs.status === 'fulfilled' ? specs.value.filter((s) => s.enabled).length : null,
      specialistsTotal: specs.status === 'fulfilled' ? specs.value.length : null,
      capabilitiesCount: caps.status === 'fulfilled' ? caps.value.length : null,
      memoryCount: mems.status === 'fulfilled' ? mems.value.length : null,
      projectsCount: projs.status === 'fulfilled' ? projs.value.length : null,
      tasksCount: tasks.status === 'fulfilled' ? tasks.value.length : null,
      voiceAvailable:
        voice.status === 'fulfilled'
          ? Boolean((voice.value as { available?: boolean }).available ?? true)
          : null,
      vision: vision.status === 'fulfilled' ? vision.value : null,
      connectorsCount: conns.status === 'fulfilled' ? conns.value.length : null,
      proactive: proactive.status === 'fulfilled' ? proactive.value : null,
    });
    setLoading(false);
  }, []);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const cards: Array<{
    id: string;
    title: string;
    primary: string;
    secondary: string;
    tab?: LucusWorkspaceTabId;
    cta?: string;
  }> = [
    {
      id: 'model-ram',
      title: 'Model & Resources',
      primary:
        data.diagnostics?.activeModel ??
        data.status?.activeModel ??
        (loading ? 'Loading...' : 'Unavailable'),
      secondary: data.status
        ? `${formatRamStatus(data.status.availableRamMb)} · State: ${data.diagnostics?.lifecycleState ?? data.status.lifecycleState}`
        : loading
          ? 'Checking resources...'
          : 'Resource status unavailable',
    },
    {
      id: 'agents',
      title: 'Agents & Capabilities',
      primary:
        data.specialistsTotal !== null
          ? `${data.specialistsEnabled ?? 0}/${data.specialistsTotal} Specialists Enabled`
          : loading
            ? 'Loading...'
            : 'Unavailable',
      secondary:
        data.capabilitiesCount !== null
          ? `${data.capabilitiesCount} registered capabilities`
          : 'Capabilities unavailable',
      tab: 'agents',
      cta: 'Open Agents',
    },
    {
      id: 'memory',
      title: 'Memory & Projects',
      primary:
        data.memoryCount !== null
          ? `${data.memoryCount} Memories`
          : loading
            ? 'Loading...'
            : 'Unavailable',
      secondary:
        data.projectsCount !== null && data.tasksCount !== null
          ? `${data.projectsCount} projects · ${data.tasksCount} tasks`
          : 'Project/task counts unavailable',
      tab: 'memory',
      cta: 'Open Memory',
    },
    {
      id: 'voice',
      title: 'Voice & Speech',
      primary:
        data.voiceAvailable === null
          ? loading
            ? 'Loading...'
            : 'Unavailable'
          : data.voiceAvailable
            ? 'Local Voice Ready'
            : 'Voice Unavailable',
      secondary: `SAPI/eSpeak: ${
        data.diagnostics ? (data.diagnostics.espeakAvailable ? 'Available' : 'Unavailable') : 'Unknown'
      }`,
      tab: 'voice',
      cta: 'Open Voice',
    },
    {
      id: 'vision',
      title: 'Vision & OCR',
      primary: data.vision
        ? data.vision.ready
          ? `VLM Ready (${data.vision.selectedPair || data.vision.provider})`
          : 'VLM Not Loaded'
        : loading
          ? 'Loading...'
          : 'Unavailable',
      secondary: data.vision
        ? `Provider: ${data.vision.provider} · Local-only: ${data.vision.localOnly ? 'Yes' : 'No'}`
        : 'Vision status unavailable',
      tab: 'vision',
      cta: 'Open Vision',
    },
    {
      id: 'connectors',
      title: 'Connector Ecosystem',
      primary:
        data.connectorsCount !== null
          ? `${data.connectorsCount} Connected Account(s)`
          : loading
            ? 'Loading...'
            : 'Unavailable',
      secondary: 'Official OAuth PKCE / DPAPI-protected',
      tab: 'connectors',
      cta: 'Open Connectors',
    },
    {
      id: 'proactive',
      title: 'Proactive Intelligence',
      primary: data.proactive
        ? `${data.proactive.config.enabled ? (data.proactive.config.paused ? 'Paused' : 'Enabled') : 'Disabled'} (${data.proactive.config.profile})`
        : loading
          ? 'Loading...'
          : 'Unavailable',
      secondary: data.proactive
        ? `${data.proactive.activeJobs} jobs · ${data.proactive.pendingSuggestions} suggestions · ${data.proactive.unreadNotifications} unread`
        : 'Proactive status unavailable',
      tab: 'proactive',
      cta: 'Open Proactive Hub',
    },
    {
      id: 'automation',
      title: 'PC Automation & Safety',
      primary: data.diagnostics
        ? data.diagnostics.emergencyStop
          ? 'EmergencyStop ACTIVE'
          : 'EmergencyStop Standby'
        : loading
          ? 'Loading...'
          : 'Unavailable',
      secondary: data.diagnostics
        ? `Local-only inference: ${data.diagnostics.localOnlyInference ? 'Enforced' : 'Unknown'}`
        : 'Safety diagnostics unavailable',
      tab: 'automation',
      cta: 'Open PC Control',
    },
  ];

  return (
    <section data-testid="lucus-global-dashboard" className="space-y-3 p-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">System Overview</h2>
          <p className="text-muted-foreground">
            Live local-first status across LUCUS models, memory, agents, voice, vision, automation, connectors, and scheduler.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSnapshot()}
          disabled={loading}
          className="rounded border border-border px-2.5 py-1 hover:bg-accent/50 disabled:opacity-50"
        >
          {loading ? 'Refreshing...' : 'Refresh Overview'}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => (
          <div
            key={card.id}
            data-testid={`dashboard-card-${card.id}`}
            className="flex flex-col justify-between rounded border border-border bg-card p-2.5 space-y-2"
          >
            <div className="space-y-1">
              <div className="font-medium text-muted-foreground">{card.title}</div>
              <div className="text-sm font-semibold">{card.primary}</div>
              <div className="text-[11px] text-muted-foreground">{card.secondary}</div>
            </div>
            {card.tab && card.cta && (
              <button
                type="button"
                onClick={() => onNavigate(card.tab!)}
                className="self-start rounded border border-border px-2 py-0.5 text-[11px] hover:bg-accent/50"
              >
                {card.cta}
              </button>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
