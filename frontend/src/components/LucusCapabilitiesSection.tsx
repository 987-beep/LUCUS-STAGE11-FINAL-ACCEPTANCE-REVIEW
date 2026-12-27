import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  fetchLucusCapabilities,
  fetchLucusCapabilityAudit,
  fetchLucusCapabilityHistory,
  installLucusCapabilityArchive,
  setLucusCapabilityPermission,
  toggleLucusCapability,
  uninstallLucusCapability,
  updateLucusCapabilityConfig,
  type LucusCapability,
  type LucusCapabilityAuditEntry,
  type LucusCapabilityHistoryEntry,
} from '../lib/lucus-api';

export function LucusCapabilitiesSection() {
  const [capabilities, setCapabilities] = useState<LucusCapability[]>([]);
  const [audit, setAudit] = useState<LucusCapabilityAuditEntry[]>([]);
  const [history, setHistory] = useState<LucusCapabilityHistoryEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('all');
  const [archivePath, setArchivePath] = useState('');
  const [confirmUninstall, setConfirmUninstall] = useState<string | null>(null);
  const [editingConfigId, setEditingConfigId] = useState<string | null>(null);
  const [configDraft, setConfigDraft] = useState('{}');

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [caps, aud, hist] = await Promise.all([
        fetchLucusCapabilities(),
        fetchLucusCapabilityAudit(),
        fetchLucusCapabilityHistory(),
      ]);
      setCapabilities(caps);
      setAudit(aud);
      setHistory(hist);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load capabilities');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const categories = useMemo(() => {
    const set = new Set<string>(['all']);
    capabilities.forEach((c) => set.add(c.category));
    return Array.from(set).sort();
  }, [capabilities]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return capabilities.filter((c) => {
      if (category !== 'all' && c.category !== category) return false;
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        c.id.toLowerCase().includes(q) ||
        c.description.toLowerCase().includes(q)
      );
    });
  }, [capabilities, category, search]);

  const stats = useMemo(() => {
    const enabled = capabilities.filter((c) => c.enabled).length;
    const untrusted = capabilities.filter((c) => c.trust_status !== 'trusted_builtin').length;
    const failures = history.filter((h) => h.status === 'blocked' || h.status === 'denied').length;
    return { total: capabilities.length, enabled, disabled: capabilities.length - enabled, untrusted, failures };
  }, [capabilities, history]);

  const handleToggle = async (cap: LucusCapability) => {
    setError(null);
    setNotice(null);
    try {
      await toggleLucusCapability(cap.id, !cap.enabled);
      setNotice(`${cap.name} ${cap.enabled ? 'disabled' : 'enabled'}.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Toggle failed');
    }
  };

  const handlePermission = async (cap: LucusCapability, perm: string, grant: boolean) => {
    setError(null);
    setNotice(null);
    try {
      await setLucusCapabilityPermission(cap.id, perm, grant);
      setNotice(`${grant ? 'Granted' : 'Revoked'} ${perm} on ${cap.id}.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Permission update failed');
    }
  };

  const handleInstall = async () => {
    if (!archivePath.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const cap = await installLucusCapabilityArchive(archivePath.trim());
      setArchivePath('');
      setNotice(`Installed ${cap.id} (untrusted, disabled by default).`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Archive install failed');
    }
  };

  const handleUninstall = async (capId: string) => {
    setError(null);
    setNotice(null);
    try {
      await uninstallLucusCapability(capId);
      setConfirmUninstall(null);
      setNotice(`Uninstalled ${capId}.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Uninstall failed');
    }
  };

  const handleSaveConfig = async (capId: string) => {
    setError(null);
    setNotice(null);
    try {
      const parsed = JSON.parse(configDraft);
      await updateLucusCapabilityConfig(capId, parsed);
      setEditingConfigId(null);
      setNotice(`Updated config for ${capId}.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Invalid JSON config');
    }
  };

  return (
    <section className="rounded border p-3 space-y-3" aria-label="Capabilities and Plugins">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-sm">Skills &amp; Plugins (Unified Registry)</h3>
        <button type="button" onClick={() => void loadAll()} className="text-xs underline">
          Refresh
        </button>
      </div>

      {/* Overview */}
      <div className="grid grid-cols-5 gap-2 text-xs">
        <div className="rounded border p-2">Total: {stats.total}</div>
        <div className="rounded border p-2">Enabled: {stats.enabled}</div>
        <div className="rounded border p-2">Disabled: {stats.disabled}</div>
        <div className="rounded border p-2">Untrusted: {stats.untrusted}</div>
        <div className="rounded border p-2">Failures: {stats.failures}</div>
      </div>

      {error && <div role="alert" className="text-xs text-red-600">{error}</div>}
      {notice && <div className="text-xs text-green-700">{notice}</div>}

      {/* Filters & local archive install */}
      <div className="flex flex-wrap gap-2 text-xs">
        <input
          type="search"
          placeholder="Search capabilities..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="border rounded px-2 py-1"
        />
        <select
          aria-label="Category filter"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          className="border rounded px-2 py-1"
        >
          {categories.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>
        <input
          type="text"
          placeholder="Local archive path (.zip)"
          value={archivePath}
          onChange={(e) => setArchivePath(e.target.value)}
          className="border rounded px-2 py-1 flex-1 min-w-[180px]"
        />
        <button type="button" onClick={() => void handleInstall()} className="border rounded px-2 py-1">
          Install Archive
        </button>
      </div>

      {/* Catalogue */}
      {loading ? (
        <div className="text-xs">Loading capabilities...</div>
      ) : filtered.length === 0 ? (
        <div className="text-xs">No capabilities match the current filter.</div>
      ) : (
        <div className="space-y-2">
          {filtered.map((cap) => {
            const untrusted = cap.trust_status !== 'trusted_builtin';
            return (
              <div key={cap.id} className="rounded border p-2 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <span className="font-medium">{cap.name}</span>{' '}
                    <span className="opacity-70">({cap.id} v{cap.version})</span>{' '}
                    <span className="px-1 rounded border">{cap.trust_status}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={untrusted}
                      onClick={() => void handleToggle(cap)}
                      className="border rounded px-2 py-0.5 disabled:opacity-50"
                    >
                      {cap.enabled ? 'Disable' : 'Enable'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingConfigId(cap.id);
                        setConfigDraft(JSON.stringify(cap.config ?? {}, null, 2));
                      }}
                      className="border rounded px-2 py-0.5"
                    >
                      Config
                    </button>
                    {untrusted && (
                      confirmUninstall === cap.id ? (
                        <>
                          <button type="button" onClick={() => void handleUninstall(cap.id)} className="border rounded px-2 py-0.5 text-red-600">
                            Confirm Uninstall
                          </button>
                          <button type="button" onClick={() => setConfirmUninstall(null)} className="border rounded px-2 py-0.5">
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button type="button" onClick={() => setConfirmUninstall(cap.id)} className="border rounded px-2 py-0.5">
                          Uninstall
                        </button>
                      )
                    )}
                  </div>
                </div>
                <div className="opacity-80">{cap.description}</div>
                {untrusted && (
                  <div className="text-amber-700">
                    Untrusted plugin: disabled by default and cannot execute inside the main backend process.
                  </div>
                )}
                {cap.required_permissions.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-1">
                    {cap.required_permissions.map((perm) => {
                      const granted = cap.granted_permissions.includes(perm);
                      return (
                        <button
                          key={perm}
                          type="button"
                          onClick={() => void handlePermission(cap, perm, !granted)}
                          className="border rounded px-1.5 py-0.5"
                        >
                          {perm}: {granted ? 'granted' : 'denied'}
                        </button>
                      );
                    })}
                  </div>
                )}
                {editingConfigId === cap.id && (
                  <div className="pt-2 space-y-1">
                    <textarea
                      aria-label={`Config JSON for ${cap.id}`}
                      value={configDraft}
                      onChange={(e) => setConfigDraft(e.target.value)}
                      className="w-full border rounded p-1 font-mono text-xs"
                      rows={3}
                    />
                    <div className="flex gap-2">
                      <button type="button" onClick={() => void handleSaveConfig(cap.id)} className="border rounded px-2 py-0.5">
                        Save Config
                      </button>
                      <button type="button" onClick={() => setEditingConfigId(null)} className="border rounded px-2 py-0.5">
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Audit & history */}
      <div className="grid grid-cols-2 gap-2 text-xs pt-2">
        <div className="rounded border p-2">
          <div className="font-medium mb-1">Recent Audit ({audit.length})</div>
          {audit.slice(-5).map((a, idx) => (
            <div key={`${a.timestamp}-${idx}`} className="truncate">
              {a.action} · {a.capabilityId} · {a.detail}
            </div>
          ))}
        </div>
        <div className="rounded border p-2">
          <div className="font-medium mb-1">Execution History ({history.length})</div>
          {history.slice(-5).map((h, idx) => (
            <div key={`${h.timestamp}-${idx}`} className="truncate">
              {h.status} · {h.capabilityId} · {h.detail}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
