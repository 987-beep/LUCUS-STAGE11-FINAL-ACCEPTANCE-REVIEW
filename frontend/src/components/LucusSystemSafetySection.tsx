import { useCallback, useEffect, useState } from 'react';
import {
  activateLucusModelWithPolicy,
  createLucusBackup,
  deleteLucusBackup,
  exportLucusDiagnostics,
  fetchLucusBackups,
  fetchLucusModelPolicy,
  restoreLucusBackup,
  restoreRecommendedModelPolicy,
  updateLucusModelPolicy,
  validateLucusBackup,
  type LucusBackupManifest,
  type LucusModelPolicy,
} from '../lib/lucus-api';

export function LucusSystemSafetySection() {
  const [policy, setPolicy] = useState<LucusModelPolicy | null>(null);
  const [backups, setBackups] = useState<LucusBackupManifest[]>([]);
  const [backupRoot, setBackupRoot] = useState('');
  const [diagPreview, setDiagPreview] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAll = useCallback(async () => {
    const [polRes, bkpRes] = await Promise.allSettled([
      fetchLucusModelPolicy(),
      fetchLucusBackups(),
    ]);
    if (polRes.status === 'fulfilled') setPolicy(polRes.value);
    if (bkpRes.status === 'fulfilled') {
      setBackups(bkpRes.value.backups);
      setBackupRoot(bkpRes.value.backupRoot);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const runAction = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setStatusMsg(null);
    try {
      await fn();
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Operation failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      data-testid="lucus-system-safety-section"
      aria-label="Model Policy, Backup & Diagnostics"
      className="border-t border-border p-3 space-y-3 text-xs"
    >
      <div className="font-semibold text-sm">Model Policy, Backup &amp; Redacted Diagnostics</div>
      {statusMsg && <div role="status" className="text-emerald-600 dark:text-emerald-400">{statusMsg}</div>}
      {error && <div role="alert" className="text-red-600 dark:text-red-400">{error}</div>}

      {/* 10.2A Model Fallback Policy */}
      <div className="rounded border border-border p-2 space-y-1.5">
        <div className="font-medium">Deterministic Model Fallback Policy</div>
        <div>
          Primary: {policy?.modelId ?? 'Unavailable'} | Fallback: {policy?.fallbackModelId ?? 'None'} | Status:{' '}
          <span className="font-semibold">{policy?.selectionStatus ?? 'Unknown'}</span>
        </div>
        {policy?.lastFailureReason && (
          <div className="text-amber-600 dark:text-amber-400">Last failure: {policy.lastFailureReason}</div>
        )}
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runAction(async () => {
                const res = await activateLucusModelWithPolicy('chat');
                setStatusMsg(`Activated ${res.selectedModel} (${res.status})`);
              })
            }
            className="rounded border border-border px-2 py-0.5 hover:bg-accent/50"
          >
            Activate with Policy
          </button>
          <button
            type="button"
            disabled={busy || !policy}
            onClick={() =>
              void runAction(async () => {
                if (!policy) return;
                await updateLucusModelPolicy({ fallback_enabled: !policy.fallbackEnabled });
                setStatusMsg(`Fallback ${!policy.fallbackEnabled ? 'enabled' : 'disabled'}.`);
              })
            }
            className="rounded border border-border px-2 py-0.5 hover:bg-accent/50"
          >
            Fallback: {policy?.fallbackEnabled ? 'Enabled' : 'Disabled'}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runAction(async () => {
                await restoreRecommendedModelPolicy();
                setStatusMsg('Restored recommended model policy.');
              })
            }
            className="rounded border border-border px-2 py-0.5 hover:bg-accent/50"
          >
            Restore Recommended
          </button>
        </div>
      </div>

      {/* 10.2B Backup & Restore */}
      <div className="rounded border border-border p-2 space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <span className="font-medium">SQLite Backup &amp; Restore ({backups.length})</span>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runAction(async () => {
                const b = await createLucusBackup('manual');
                setStatusMsg(`Backup created: ${b.backupId}`);
              })
            }
            className="rounded border border-border px-2 py-0.5 hover:bg-accent/50"
          >
            Create Backup
          </button>
        </div>
        {backupRoot && <div className="text-[11px] text-muted-foreground">Location: {backupRoot}</div>}
        {backups.slice(0, 4).map((b) => (
          <div key={b.backupId} className="flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-1">
            <span>{b.backupId} ({b.complete ? 'complete' : 'incomplete'})</span>
            <span className="flex gap-1">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void runAction(async () => {
                    const v = await validateLucusBackup(b.backupId);
                    setStatusMsg(`Validated ${v.backupId}: ${v.willRestore.join(', ')}`);
                  })
                }
                className="rounded border border-border px-1.5 py-0.5"
              >
                Validate
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (!window.confirm(`Restore backup ${b.backupId}? A recovery backup will be created first.`)) return;
                  void runAction(async () => {
                    const r = await restoreLucusBackup(b.backupId, true);
                    setStatusMsg(`Restored ${r.backupId} (recovery: ${r.recoveryBackupId})`);
                  });
                }}
                className="rounded border border-border px-1.5 py-0.5"
              >
                Restore
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (!window.confirm(`Delete backup ${b.backupId}?`)) return;
                  void runAction(async () => {
                    await deleteLucusBackup(b.backupId, true);
                    setStatusMsg(`Deleted backup ${b.backupId}`);
                  });
                }}
                className="rounded border border-border px-1.5 py-0.5"
              >
                Delete
              </button>
            </span>
          </div>
        ))}
      </div>

      {/* 10.2C Redacted Diagnostics Export */}
      <div className="rounded border border-border p-2 space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <span className="font-medium">Redacted Diagnostics Export</span>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runAction(async () => {
                const pkg = await exportLucusDiagnostics();
                setDiagPreview(JSON.stringify(pkg, null, 2));
                setStatusMsg('Diagnostics package generated (secrets & personal data excluded).');
              })
            }
            className="rounded border border-border px-2 py-0.5 hover:bg-accent/50"
          >
            Export Redacted Diagnostics
          </button>
        </div>
        <div className="text-[11px] text-muted-foreground">
          Excludes passwords, OAuth tokens, API keys, DPAPI vault blobs, cookies, conversations, and personal memories.
        </div>
        {diagPreview && (
          <pre className="max-h-40 overflow-auto rounded border border-border bg-background p-2 text-[10px]">
            {diagPreview}
          </pre>
        )}
      </div>
    </section>
  );
}
