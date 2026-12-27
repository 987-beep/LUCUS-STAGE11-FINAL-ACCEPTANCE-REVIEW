import { useCallback, useEffect, useState } from 'react';
import {
  fetchLucusDiagnostics,
  fetchLucusStatus,
  resetEmergencyStop,
  triggerEmergencyStop,
  type LucusDiagnostics,
} from '../lib/lucus-api';
import { formatRamStatus, type LucusSystemStatus, type ModelLifecycleState } from '../lib/lucus-status';

export interface LucusGlobalEmergencyBarProps {
  onEmergencyStopChange?: (stopped: boolean) => void;
  onLifecycleStateChange?: (state: ModelLifecycleState | null) => void;
}

export function LucusGlobalEmergencyBar({
  onEmergencyStopChange,
  onLifecycleStateChange,
}: LucusGlobalEmergencyBarProps) {
  const [status, setStatus] = useState<LucusSystemStatus | null>(null);
  const [diagnostics, setDiagnostics] = useState<LucusDiagnostics | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionPending, setActionPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmation, setConfirmation] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    const [stRes, diagRes] = await Promise.allSettled([
      fetchLucusStatus(),
      fetchLucusDiagnostics(),
    ]);

    if (stRes.status === 'fulfilled') {
      setStatus(stRes.value);
      onLifecycleStateChange?.(stRes.value.lifecycleState);
    } else {
      setStatus(null);
      onLifecycleStateChange?.(null);
    }

    if (diagRes.status === 'fulfilled') {
      setDiagnostics(diagRes.value);
      onEmergencyStopChange?.(diagRes.value.emergencyStop);
    } else {
      setDiagnostics(null);
    }

    if (stRes.status === 'rejected' && diagRes.status === 'rejected') {
      setError('Backend status unavailable');
    } else {
      setError(null);
    }
    setLoading(false);
  }, [onEmergencyStopChange]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleTriggerStop = async () => {
    setActionPending(true);
    setError(null);
    setConfirmation(null);
    try {
      const res = await triggerEmergencyStop();
      setDiagnostics((prev) =>
        prev ? { ...prev, emergencyStop: res.emergencyStop } : prev,
      );
      onEmergencyStopChange?.(res.emergencyStop);
      setConfirmation(
        res.emergencyStop
          ? 'EmergencyStop confirmed active by backend.'
          : 'EmergencyStop state updated.',
      );
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to trigger EmergencyStop');
    } finally {
      setActionPending(false);
    }
  };

  const handleResetStop = async () => {
    setActionPending(true);
    setError(null);
    setConfirmation(null);
    try {
      const res = await resetEmergencyStop();
      setDiagnostics((prev) =>
        prev ? { ...prev, emergencyStop: res.emergencyStop } : prev,
      );
      onEmergencyStopChange?.(res.emergencyStop);
      setConfirmation(
        !res.emergencyStop
          ? 'EmergencyStop reset confirmed. Automation remains manual until resumed.'
          : 'EmergencyStop remains active.',
      );
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to reset EmergencyStop');
    } finally {
      setActionPending(false);
    }
  };

  const appState = loading
    ? 'Checking...'
    : status || diagnostics
      ? 'Connected'
      : 'Unavailable';

  const modelLabel =
    diagnostics?.activeModel ?? status?.activeModel ?? (loading ? 'Loading...' : 'Unavailable');
  const lifecycleLabel =
    diagnostics?.lifecycleState ?? status?.lifecycleState ?? (loading ? '...' : 'Unknown');
  const ramLabel = status
    ? formatRamStatus(status.availableRamMb)
    : loading
      ? 'RAM: ...'
      : 'RAM: Unavailable';
  const emergencyState = diagnostics
    ? diagnostics.emergencyStop
      ? 'ACTIVE'
      : 'Standby'
    : loading
      ? 'Checking...'
      : 'Unknown';

  return (
    <header
      data-testid="lucus-global-status-bar"
      className="border-b border-border bg-card/80 px-3 py-2 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-semibold tracking-tight text-sm">LUCUS Workspace</span>
          <span
            data-testid="global-app-state"
            className="rounded border border-border px-2 py-0.5"
          >
            System: {appState}
          </span>
          <span
            data-testid="global-model-state"
            className="rounded border border-border px-2 py-0.5"
          >
            Model: {modelLabel} ({lifecycleLabel})
          </span>
          <span
            data-testid="global-ram-state"
            className="rounded border border-border px-2 py-0.5"
          >
            {ramLabel}
          </span>
          <span
            data-testid="global-estop-state"
            className={`rounded border px-2 py-0.5 font-medium ${
              diagnostics?.emergencyStop
                ? 'border-red-500 text-red-500'
                : 'border-border'
            }`}
          >
            EmergencyStop: {emergencyState}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading || actionPending}
            className="rounded border border-border px-2 py-1 hover:bg-accent/50 disabled:opacity-50"
          >
            Refresh
          </button>
          <button
            type="button"
            data-testid="global-emergency-stop-btn"
            onClick={() => void handleTriggerStop()}
            disabled={actionPending}
            className="rounded border border-red-600 bg-red-600/15 px-2.5 py-1 font-medium text-red-600 hover:bg-red-600/25 disabled:opacity-50 dark:text-red-400"
          >
            Emergency Stop
          </button>
          <button
            type="button"
            data-testid="global-emergency-reset-btn"
            onClick={() => void handleResetStop()}
            disabled={actionPending || diagnostics?.emergencyStop === false}
            className="rounded border border-border px-2 py-1 hover:bg-accent/50 disabled:opacity-50"
          >
            Reset Stop
          </button>
        </div>
      </div>

      {confirmation && (
        <div role="status" className="mt-1.5 text-emerald-600 dark:text-emerald-400">
          {confirmation}
        </div>
      )}
      {error && (
        <div role="alert" className="mt-1.5 text-red-600 dark:text-red-400">
          {error}
        </div>
      )}
    </header>
  );
}
