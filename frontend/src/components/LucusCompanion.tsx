import { useCallback, useEffect, useState } from 'react';
import {
  fetchLucusCompanionConfig,
  updateLucusCompanionConfig,
  type LucusCompanionConfig,
} from '../lib/lucus-api';
import type { ModelLifecycleState, VoiceStatus } from '../lib/lucus-status';

export type LucusCompanionState =
  | 'idle'
  | 'thinking'
  | 'listening'
  | 'speaking'
  | 'working'
  | 'success'
  | 'warning'
  | 'error'
  | 'emergency_stop'
  | 'sleeping';

export function deriveCompanionState(params: {
  enabled: boolean;
  paused: boolean;
  emergencyStopped: boolean;
  lifecycleState?: ModelLifecycleState | null;
  voiceStatus?: VoiceStatus | null;
  hasError?: boolean;
  hasWarning?: boolean;
  isWorking?: boolean;
  recentSuccess?: boolean;
}): LucusCompanionState {
  if (!params.enabled || params.paused) return 'sleeping';
  if (params.emergencyStopped) return 'emergency_stop';
  if (params.hasError || params.lifecycleState === 'FAILED' || params.voiceStatus === 'error') {
    return 'error';
  }
  if (params.voiceStatus === 'listening') return 'listening';
  if (params.voiceStatus === 'speaking') return 'speaking';
  if (params.lifecycleState === 'LOADING' || params.voiceStatus === 'transcribing') return 'thinking';
  if (params.isWorking) return 'working';
  if (params.hasWarning) return 'warning';
  if (params.recentSuccess) return 'success';
  return 'idle';
}

const STATE_LABELS: Record<LucusCompanionState, string> = {
  idle: 'Idle',
  thinking: 'Thinking',
  listening: 'Listening',
  speaking: 'Speaking',
  working: 'Working',
  success: 'Ready',
  warning: 'Caution',
  error: 'Error',
  emergency_stop: 'EmergencyStop',
  sleeping: 'Sleeping',
};

export interface LucusCompanionProps {
  emergencyStopped?: boolean;
  lifecycleState?: ModelLifecycleState | null;
  voiceStatus?: VoiceStatus | null;
  isWorking?: boolean;
  hasWarning?: boolean;
  hasError?: boolean;
}

export function LucusCompanion({
  emergencyStopped = false,
  lifecycleState = null,
  voiceStatus = null,
  isWorking = false,
  hasWarning = false,
  hasError = false,
}: LucusCompanionProps) {
  const [config, setConfig] = useState<LucusCompanionConfig>({
    enabled: false,
    paused: false,
    visible: true,
    reducedMotion: false,
  });
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setConfig(await fetchLucusCompanionConfig());
      setError(null);
    } catch {
      // Keep safe default-off state when backend is unavailable
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const patchConfig = async (patch: Partial<LucusCompanionConfig>) => {
    setError(null);
    try {
      setConfig(await updateLucusCompanionConfig(patch));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to update companion preferences');
    }
  };

  const state = deriveCompanionState({
    enabled: config.enabled,
    paused: config.paused,
    emergencyStopped,
    lifecycleState,
    voiceStatus,
    isWorking,
    hasWarning,
    hasError,
  });

  const animateClass =
    config.enabled && !config.paused && !config.reducedMotion && state !== 'sleeping'
      ? 'motion-safe:transition-transform motion-safe:duration-300'
      : '';

  const eyeColor =
    state === 'emergency_stop' || state === 'error'
      ? '#ef4444'
      : state === 'warning'
        ? '#f59e0b'
        : state === 'listening' || state === 'speaking'
          ? '#10b981'
          : '#38bdf8';

  return (
    <aside
      data-testid="lucus-companion"
      aria-label="LUCUS Companion"
      className="mt-3 rounded border border-border bg-card/60 p-2 text-[11px] space-y-1.5"
    >
      <div className="flex items-center justify-between gap-1">
        <span className="font-semibold">Companion</span>
        <span data-testid="companion-state-badge" className="rounded border border-border px-1.5 py-0.5">
          {STATE_LABELS[state]}
        </span>
      </div>

      {config.enabled && config.visible && (
        <div className={`flex items-center justify-center py-1 ${animateClass}`}>
          <svg
            width="48"
            height="42"
            viewBox="0 0 64 56"
            role="img"
            aria-label={`LUCUS Cat Companion (${STATE_LABELS[state]})`}
          >
            {/* Ears */}
            <polygon points="12,22 18,4 28,16" fill="currentColor" opacity="0.85" />
            <polygon points="52,22 46,4 36,16" fill="currentColor" opacity="0.85" />
            {/* Head */}
            <ellipse cx="32" cy="31" rx="22" ry="18" fill="currentColor" opacity="0.9" />
            {/* Eyes */}
            {state === 'sleeping' ? (
              <>
                <line x1="20" y1="29" x2="27" y2="29" stroke="#0f172a" strokeWidth="2.5" strokeLinecap="round" />
                <line x1="37" y1="29" x2="44" y2="29" stroke="#0f172a" strokeWidth="2.5" strokeLinecap="round" />
              </>
            ) : (
              <>
                <circle cx="23.5" cy="29" r="3" fill={eyeColor} />
                <circle cx="40.5" cy="29" r="3" fill={eyeColor} />
              </>
            )}
            {/* Nose / mouth */}
            <polygon points="30,35 34,35 32,38" fill="#f472b6" />
          </svg>
        </div>
      )}

      <div className="flex flex-wrap gap-1">
        <button
          type="button"
          data-testid="companion-toggle-btn"
          onClick={() => void patchConfig({ enabled: !config.enabled })}
          className="rounded border border-border px-1.5 py-0.5 hover:bg-accent/50"
        >
          {config.enabled ? 'Disable' : 'Enable'}
        </button>
        {config.enabled && (
          <>
            <button
              type="button"
              onClick={() => void patchConfig({ paused: !config.paused })}
              className="rounded border border-border px-1.5 py-0.5 hover:bg-accent/50"
            >
              {config.paused ? 'Resume' : 'Pause'}
            </button>
            <button
              type="button"
              onClick={() => void patchConfig({ visible: !config.visible })}
              className="rounded border border-border px-1.5 py-0.5 hover:bg-accent/50"
            >
              {config.visible ? 'Hide' : 'Show'}
            </button>
            <button
              type="button"
              onClick={() => void patchConfig({ reducedMotion: !config.reducedMotion })}
              className="rounded border border-border px-1.5 py-0.5 hover:bg-accent/50"
            >
              {config.reducedMotion ? 'Motion: Off' : 'Motion: On'}
            </button>
          </>
        )}
      </div>
      {error && <div role="alert" className="text-red-500">{error}</div>}
    </aside>
  );
}
