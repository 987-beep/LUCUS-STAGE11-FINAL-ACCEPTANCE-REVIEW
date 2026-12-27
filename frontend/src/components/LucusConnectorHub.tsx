import { useCallback, useEffect, useState } from 'react';
import {
  connectLucusAccount,
  fetchLucusConnectorAccounts,
  fetchLucusConnectorCatalog,
  revokeLucusAccount,
  type LucusConnectedAccount,
  type LucusConnectorProvider,
} from '../lib/lucus-api';

export function LucusConnectorHub() {
  const [catalog, setCatalog] = useState<LucusConnectorProvider[]>([]);
  const [accounts, setAccounts] = useState<LucusConnectedAccount[]>([]);
  const [providerId, setProviderId] = useState('github');
  const [label, setLabel] = useState('personal');
  const [identity, setIdentity] = useState('');
  const [secret, setSecret] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [cat, accs] = await Promise.all([
        fetchLucusConnectorCatalog(),
        fetchLucusConnectorAccounts(),
      ]);
      setCatalog(cat);
      setAccounts(accs);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load Connector Hub');
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleConnect = async () => {
    if (!identity.trim() || !secret.trim()) return;
    setError(null);
    setNotice(null);
    try {
      const acc = await connectLucusAccount({
        provider_id: providerId,
        label: label.trim() || 'default',
        account_identity: identity.trim(),
        auth_method: 'api_token',
        secret,
      });
      setSecret('');
      setIdentity('');
      setNotice(`Connected ${acc.provider_id} (${acc.label}) with default-deny permissions.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Connection failed');
    }
  };

  const handleRevoke = async (accountId: string) => {
    setError(null);
    setNotice(null);
    try {
      await revokeLucusAccount(accountId);
      setNotice(`Revoked ${accountId} and deleted stored credential.`);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Revoke failed');
    }
  };

  return (
    <section className="rounded border p-3 space-y-2 text-xs" aria-label="Connector Hub">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-sm">External Connector Hub (DPAPI Protected)</h3>
        <button type="button" onClick={() => void loadAll()} className="underline">
          Refresh
        </button>
      </div>

      <div className="flex gap-2">
        <span className="rounded border px-2 py-0.5">Providers: {catalog.length}</span>
        <span className="rounded border px-2 py-0.5">
          Connected: {accounts.filter((a) => a.state === 'connected').length}
        </span>
      </div>

      {error && <div role="alert" className="text-red-600">{error}</div>}
      {notice && <div className="text-green-700">{notice}</div>}

      <div className="flex flex-wrap gap-2 items-center">
        <select
          aria-label="Connector provider"
          value={providerId}
          onChange={(e) => setProviderId(e.target.value)}
          className="border rounded px-2 py-1"
        >
          {catalog.length === 0 ? (
            <option value="github">GitHub</option>
          ) : (
            catalog.map((p) => (
              <option key={p.id} value={p.id} disabled={!p.enabledByDefault}>
                {p.name} ({p.category}){!p.enabledByDefault ? ' [Disabled]' : ''}
              </option>
            ))
          )}
        </select>
        <input
          type="text"
          placeholder="Account label (e.g. work)"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          className="border rounded px-2 py-1"
        />
        <input
          type="text"
          placeholder="Account identity"
          value={identity}
          onChange={(e) => setIdentity(e.target.value)}
          className="border rounded px-2 py-1"
        />
        <input
          type="password"
          placeholder="Token / API key (stored via DPAPI)"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          className="border rounded px-2 py-1"
        />
        <button type="button" onClick={() => void handleConnect()} className="border rounded px-3 py-1">
          Connect Account
        </button>
      </div>

      {accounts.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Connected Accounts</div>
          {accounts.map((a) => (
            <div key={a.account_id} className="flex items-center justify-between gap-2">
              <span>
                {a.provider_id} · {a.label} ({a.account_identity}) · {a.state}
              </span>
              {a.state !== 'revoked' && (
                <button type="button" onClick={() => void handleRevoke(a.account_id)} className="underline text-red-600">
                  Revoke
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
