import { useEffect, useRef, useState } from 'react';
import { LucusCapabilitiesSection } from './LucusCapabilitiesSection';
import { LucusConnectorHub } from './LucusConnectorHub';
import { LucusGlobalDashboard, type LucusWorkspaceTabId } from './LucusGlobalDashboard';
import { LucusPCControlWorkspace } from './LucusPCControlWorkspace';
import { LucusProactiveHub } from './LucusProactiveHub';
import { LucusSystemSafetySection } from './LucusSystemSafetySection';
import { LucusVisionSection } from './LucusVisionSection';
import { LucusVoiceConversationSection } from './LucusVoiceConversationSection';
import { LucusWorkspaceShell } from './LucusWorkspaceShell';
import {
  activateLucusModel,
  cancelLucusOperation,
  createLucusConversation,
  createLucusMemory,
  deleteLucusConversation,
  deleteLucusMemory,
  editLucusMemory,
  exportLucusMemories,
  fetchLucusAdapters,
  fetchLucusConversationDetail,
  fetchLucusConversations,
  fetchLucusDiagnostics,
  fetchLucusIdentity,
  fetchLucusMemories,
  fetchLucusModelInventory,
  fetchLucusOperations,
  fetchLucusPrimaryModel,
  fetchLucusRuntimeStatus,
  fetchLucusSkills,
  fetchLucusSpecialists,
  fetchLucusStatus,
  resetEmergencyStop,
  resetLucusIdentity,
  saveLucusIdentity,
  searchLucusConversations,
  switchLucusPrimaryModel,
  toggleLucusSkill,
  toggleLucusSpecialist,
  transcribeLucusAudio,
  triggerEmergencyStop,
  unloadLucusModel,
  updateLucusConversation,
  type LucusAppAdapter,
  type LucusConversation,
  type LucusConversationMessage,
  type LucusDiagnostics,
  type LucusIdentity,
  type LucusMemoryItem,
  type LucusModelInventoryResponse,
  type LucusOperationRecord,
  type LucusPrimaryModel,
  type LucusRuntimeStatus,
  type LucusOperationState,
  type LucusSkillItem,
  type LucusSpecialist,
} from '../lib/lucus-api';
import { formatRamStatus, isInsufficientMemoryError, type LucusSystemStatus } from '../lib/lucus-status';

export function LucusStatusBar() {
  const [status, setStatus] = useState<LucusSystemStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [modelInput, setModelInput] = useState('qwen2.5:1.5b');
  const [loading, setLoading] = useState(false);

  const refresh = async () => {
    try {
      setStatus(await fetchLucusStatus());
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Status unavailable');
    }
  };

  useEffect(() => {
    void refresh();
  }, []);

  const handleActivate = async () => {
    if (!modelInput.trim()) return;
    setLoading(true);
    setError(null);
    try {
      await activateLucusModel(modelInput.trim());
      await refresh();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Activation failed');
    } finally {
      setLoading(false);
    }
  };

  const handleUnload = async () => {
    setLoading(true);
    setError(null);
    try {
      await unloadLucusModel();
      await refresh();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Unload failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div data-testid="lucus-status-bar" className="flex flex-wrap items-center gap-2 text-xs px-3 py-1 border-t">
      <span>Model: {status?.activeModel ?? 'none'}</span>
      <span>State: {status?.lifecycleState ?? 'IDLE'}</span>
      <span>{status ? formatRamStatus(status.availableRamMb) : 'RAM: --'}</span>
      <span>Queue: {status?.queuedRequests ?? 0}</span>
      <span>Voice: {status?.voiceStatus ?? 'idle'}</span>
      <input
        aria-label="Model name"
        value={modelInput}
        onChange={(e) => setModelInput(e.target.value)}
        className="border px-1 py-0.5 rounded"
      />
      <button type="button" onClick={handleActivate} disabled={loading}>
        {loading ? 'Working...' : 'Activate'}
      </button>
      {status?.activeModel && (
        <button type="button" onClick={handleUnload} disabled={loading}>
          Unload
        </button>
      )}
      <button type="button" onClick={refresh} disabled={loading}>
        Refresh
      </button>
      {error && (
        <span
          role="alert"
          className={isInsufficientMemoryError(error) ? 'text-amber-600 font-medium' : 'text-red-500'}
        >
          {error}
        </span>
      )}
    </div>
  );
}

export function LucusMemoryPanel() {
  const [items, setItems] = useState<LucusMemoryItem[]>([]);
  const [draft, setDraft] = useState('');
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = async () => {
    try {
      setItems(await fetchLucusMemories());
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load memories');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleAdd = async () => {
    if (!draft.trim()) return;
    setNotice(null);
    try {
      await createLucusMemory(draft.trim());
      setDraft('');
      setNotice('Memory saved');
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to add memory');
    }
  };

  const startEdit = (item: LucusMemoryItem) => {
    setEditingId(item.id);
    setEditDraft(item.content);
    setError(null);
  };

  const handleSaveEdit = async (id: number) => {
    if (!editDraft.trim()) return;
    try {
      await editLucusMemory(id, editDraft.trim());
      setEditingId(null);
      setEditDraft('');
      setNotice('Memory updated');
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to update memory');
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteLucusMemory(id);
      if (editingId === id) {
        setEditingId(null);
        setEditDraft('');
      }
      setNotice('Memory deleted');
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to delete memory');
    }
  };

  const handleExport = async () => {
    try {
      const exported = await exportLucusMemories();
      const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'lucus-memories.json';
      a.click();
      URL.revokeObjectURL(url);
      setNotice(`Exported ${exported.length} memories`);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to export memories');
    }
  };

  return (
    <div data-testid="lucus-memory-panel" className="text-xs px-3 py-1 border-t">
      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label="New memory"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Add personal memory..."
          className="border px-1 py-0.5 rounded"
        />
        <button type="button" onClick={handleAdd}>Save Memory</button>
        <button type="button" onClick={handleExport}>Export</button>
        {notice && <span className="text-green-600">{notice}</span>}
      </div>
      {error && <span role="alert" className="text-red-500">{error}</span>}
      <ul className="mt-1 space-y-1">
        {items.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-2">
            {editingId === m.id ? (
              <>
                <input
                  aria-label="Edit memory"
                  value={editDraft}
                  onChange={(e) => setEditDraft(e.target.value)}
                  className="border px-1 py-0.5 rounded"
                />
                <button type="button" onClick={() => handleSaveEdit(m.id)}>Save</button>
                <button type="button" onClick={() => setEditingId(null)}>Cancel</button>
              </>
            ) : (
              <>
                <span>{m.content}</span>
                <span className="opacity-60">[{m.provenance}]</span>
                <button type="button" onClick={() => startEdit(m)}>Edit</button>
                <button type="button" onClick={() => handleDelete(m.id)}>Delete</button>
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PttButton({ onSubmitTranscript }: { onSubmitTranscript?: (text: string) => void }) {
  const [transcript, setTranscript] = useState('');
  const [status, setStatus] = useState<'idle' | 'recording' | 'transcribing' | 'error'>('idle');
  const [error, setError] = useState<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const cancelledRef = useRef(false);

  const stopTracks = () => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  };

  useEffect(() => () => stopTracks(), []);

  const handleStartRecording = async () => {
    setError(null);
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      setStatus('error');
      setError('Microphone capture is not supported in this environment.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      cancelledRef.current = false;

      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        stopTracks();
        if (cancelledRef.current) {
          chunksRef.current = [];
          setStatus('idle');
          return;
        }
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        chunksRef.current = [];
        setStatus('transcribing');
        try {
          const data = await transcribeLucusAudio(blob, 'recording.webm');
          setTranscript(data.text || '');
          setStatus('idle');
        } catch (e: unknown) {
          setStatus('error');
          setError(e instanceof Error ? e.message : 'Transcription failed');
        }
      };
      recorder.start();
      setStatus('recording');
    } catch (e: unknown) {
      stopTracks();
      setStatus('error');
      setError(e instanceof Error ? e.message : 'Microphone permission denied');
    }
  };

  const handleStopRecording = () => {
    cancelledRef.current = false;
    recorderRef.current?.stop();
  };

  const handleCancelRecording = () => {
    cancelledRef.current = true;
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop();
    } else {
      stopTracks();
      setStatus('idle');
    }
    setTranscript('');
    setError(null);
  };

  return (
    <div data-testid="lucus-ptt-button" className="flex flex-wrap items-center gap-2 text-xs px-3 py-1 border-t">
      {status === 'recording' ? (
        <>
          <button type="button" onClick={handleStopRecording}>Stop &amp; Transcribe</button>
          <button type="button" onClick={handleCancelRecording}>Cancel</button>
          <span>Recording...</span>
        </>
      ) : (
        <button type="button" onClick={handleStartRecording} disabled={status === 'transcribing'}>
          {status === 'transcribing' ? 'Transcribing...' : 'Push to Talk'}
        </button>
      )}
      {error && <span role="alert" className="text-red-500">{error}</span>}
      {transcript && (
        <>
          <input
            aria-label="Transcript"
            value={transcript}
            onChange={(e) => setTranscript(e.target.value)}
            className="border px-1 py-0.5 rounded"
          />
          <button
            type="button"
            onClick={() => {
              onSubmitTranscript?.(transcript);
              setTranscript('');
            }}
          >
            Send Transcript
          </button>
          <button type="button" onClick={handleCancelRecording}>
            Cancel
          </button>
        </>
      )}
    </div>
  );
}

const OPERATION_STATE_LABELS: Record<LucusOperationState, string> = {
  queued: 'Queued',
  running: 'Running',
  completed: 'Completed',
  failed: 'Failed',
  cancellation_requested: 'Cancellation requested',
  cancelled: 'Cancelled',
  timed_out: 'Timed out',
  interrupted: 'Interrupted',
};

export function formatOperationStateLabel(state: LucusOperationState): string {
  return OPERATION_STATE_LABELS[state] ?? state;
}

export function isOperationCancellable(op: Pick<LucusOperationRecord, 'state' | 'cancellable'>): boolean {
  return op.cancellable && (op.state === 'queued' || op.state === 'running');
}

export function LucusControlCenter() {
  const [diag, setDiag] = useState<LucusDiagnostics | null>(null);
  const [skills, setSkills] = useState<LucusSkillItem[]>([]);
  const [adapters, setAdapters] = useState<LucusAppAdapter[]>([]);
  const [operations, setOperations] = useState<LucusOperationRecord[]>([]);
  const [inventory, setInventory] = useState<LucusModelInventoryResponse | null>(null);
  const [runtimeStatus, setRuntimeStatus] = useState<LucusRuntimeStatus | null>(null);
  const [primaryModel, setPrimaryModel] = useState<LucusPrimaryModel | null>(null);
  const [selectedPrimary, setSelectedPrimary] = useState('');
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    try {
      const [d, s, a, ops, inv, rt, pm] = await Promise.all([
        fetchLucusDiagnostics(),
        fetchLucusSkills(),
        fetchLucusAdapters(),
        fetchLucusOperations().catch(() => [] as LucusOperationRecord[]),
        fetchLucusModelInventory().catch(() => null),
        fetchLucusRuntimeStatus().catch(() => null),
        fetchLucusPrimaryModel().catch(() => null),
      ]);
      setDiag(d);
      setSkills(s);
      setAdapters(a);
      setOperations(ops);
      setInventory(inv);
      setRuntimeStatus(rt);
      setPrimaryModel(pm);
      if (pm && !selectedPrimary) setSelectedPrimary(pm.modelId);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Diagnostics unavailable');
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleStop = async () => {
    try {
      await triggerEmergencyStop();
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Emergency stop failed');
    }
  };

  const handleReset = async () => {
    try {
      await resetEmergencyStop();
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Reset failed');
    }
  };

  const handleToggle = async (name: string, enabled: boolean) => {
    try {
      await toggleLucusSkill(name, enabled);
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Skill toggle failed');
    }
  };

  const handleCancelOp = async (operationId: string) => {
    try {
      await cancelLucusOperation(operationId);
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Operation cancel failed');
    }
  };

  const handleSwitchPrimary = async () => {
    if (!selectedPrimary.trim()) return;
    try {
      await switchLucusPrimaryModel(selectedPrimary.trim());
      await loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Primary model switch failed');
    }
  };

  return (
    <div data-testid="lucus-control-center" className="text-xs px-3 py-1 border-t space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span>
          PC Control: {diag?.emergencyStop ? 'EMERGENCY STOP ACTIVE' : 'Ready (Approval-Gated)'}
        </span>
        <button type="button" onClick={handleStop} className="text-red-600 font-medium">
          Emergency Stop
        </button>
        {diag?.emergencyStop && (
          <button type="button" onClick={handleReset}>Reset Stop</button>
        )}
        {diag && (
          <span className="opacity-75">
            Mode: background (no auto-fallback) · {diag.os} · {diag.cpuCoresPhysical}C/{diag.cpuCoresLogical}T · {formatRamStatus(diag.availableRamMb)} · Local-Only: {diag.localOnlyInference ? 'ON' : 'OFF'}
          </span>
        )}
      </div>
      {error && <span role="alert" className="text-red-500">{error}</span>}
      <div className="flex flex-wrap gap-2">
        {skills.map((s) => (
          <button
            key={s.name}
            type="button"
            onClick={() => handleToggle(s.name, !s.enabled)}
            disabled={!s.trustedBuiltin}
            className="border px-1.5 py-0.5 rounded"
          >
            {s.name}: {s.enabled ? 'ON' : 'OFF'}
          </button>
        ))}
      </div>
      {adapters.length > 0 && (
        <div className="flex flex-wrap gap-2 opacity-80">
          {adapters.map((a) => (
            <span key={a.adapterId} className="border px-1.5 py-0.5 rounded">
              {a.adapterId} ({a.supportedOperations.join(', ')}) [{a.compatibilityStatus}]
            </span>
          ))}
        </div>
      )}
      {operations.length > 0 && (
        <div data-testid="lucus-operations-list" className="space-y-0.5 pt-1">
          {operations.slice(-5).reverse().map((op) => (
            <div key={op.operationId} className="flex flex-wrap items-center gap-2 border px-1.5 py-0.5 rounded">
              <span className="font-mono">{op.operationId}</span>
              <span>{op.adapterId}:{op.operation}</span>
              <span className="font-medium">{formatOperationStateLabel(op.state)}</span>
              {op.dispatchedToOs && <span className="opacity-75">(OS dispatched)</span>}
              {isOperationCancellable(op) && (
                <button
                  type="button"
                  onClick={() => handleCancelOp(op.operationId)}
                  className="text-amber-600 underline"
                >
                  Cancel
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {runtimeStatus && (
        <div data-testid="lucus-runtime-status" className="opacity-85">
          Runtime: {runtimeStatus.runtimeName} · State: <span className="font-medium">{runtimeStatus.state}</span>
          {runtimeStatus.activeModel && ` · Model: ${runtimeStatus.activeModel}`}
          {runtimeStatus.lastError && <span className="text-red-500"> · {runtimeStatus.lastError}</span>}
        </div>
      )}
      {primaryModel && (
        <div data-testid="lucus-primary-model" className="flex flex-wrap items-center gap-2 border px-1.5 py-0.5 rounded">
          <span>
            Primary: <span className="font-medium">{primaryModel.modelId}</span> ({primaryModel.sizeGib.toFixed(2)} GiB · ctx={primaryModel.ctxSize} · {primaryModel.runtime} · thinking={primaryModel.enableThinking ? 'on' : 'off'} · {primaryModel.active ? 'ACTIVE' : 'INACTIVE'})
          </span>
          {inventory && inventory.models.length > 0 && (
            <>
              <select
                aria-label="Select primary model"
                value={selectedPrimary}
                onChange={(e) => setSelectedPrimary(e.target.value)}
                className="border rounded px-1 py-0.5 bg-transparent"
              >
                {inventory.models
                  .filter((m) => m.category !== 'Multimodal projector' && m.category !== 'Embedding model' && m.category !== 'Speech recognition model')
                  .map((m) => (
                    <option key={m.filename} value={m.filename}>
                      {m.filename}
                    </option>
                  ))}
              </select>
              <button type="button" onClick={handleSwitchPrimary} className="border px-1.5 py-0.5 rounded">
                Switch Primary
              </button>
            </>
          )}
        </div>
      )}
      {inventory && inventory.models.length > 0 && (
        <div data-testid="lucus-model-inventory" className="pt-1 space-y-0.5 opacity-85">
          <div>
            Local Models ({inventory.models.length}) · Recommended ({inventory.recommendationStatus}):{' '}
            <span className="font-medium">{inventory.recommendedPrimary}</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {inventory.models.map((m) => (
              <span key={m.filename} className="border px-1.5 py-0.5 rounded">
                {m.filename} · {m.category} · {m.sizeGib.toFixed(2)} GiB · {m.quantization} · {m.runtimeCompatibility} · Benchmarked: {m.benchmarked ? 'Yes' : 'No'}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export function LucusIdentityEditor() {
  const [identity, setIdentity] = useState<LucusIdentity | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = async () => {
    try {
      const data = await fetchLucusIdentity();
      setIdentity(data);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Identity unavailable');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleSave = async () => {
    if (!identity) return;
    setSaving(true);
    setNotice(null);
    try {
      const saved = await saveLucusIdentity(identity);
      setIdentity(saved);
      setError(null);
      setNotice('Identity saved');
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const def = await resetLucusIdentity();
      setIdentity(def);
      setError(null);
      setNotice('Defaults restored');
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Reset failed');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div data-testid="lucus-identity-editor" className="text-xs px-3 py-1 border-t space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Identity & Personality</span>
        {identity && (
          <>
            <input
              aria-label="Assistant name"
              value={identity.assistantName}
              onChange={(e) => setIdentity({ ...identity, assistantName: e.target.value })}
              className="border rounded px-1 py-0.5 w-24 bg-transparent"
            />
            <select
              aria-label="Tone"
              value={identity.tone}
              onChange={(e) => setIdentity({ ...identity, tone: e.target.value as LucusIdentity['tone'] })}
              className="border rounded px-1 py-0.5 bg-transparent"
            >
              <option value="friendly">friendly</option>
              <option value="casual">casual</option>
              <option value="professional">professional</option>
              <option value="calm">calm</option>
            </select>
            <select
              aria-label="Response length"
              value={identity.responseLength}
              onChange={(e) => setIdentity({ ...identity, responseLength: e.target.value as LucusIdentity['responseLength'] })}
              className="border rounded px-1 py-0.5 bg-transparent"
            >
              <option value="concise">concise</option>
              <option value="balanced">balanced</option>
              <option value="detailed">detailed</option>
            </select>
            <select
              aria-label="Default language"
              value={identity.defaultLanguage}
              onChange={(e) => setIdentity({ ...identity, defaultLanguage: e.target.value as LucusIdentity['defaultLanguage'] })}
              className="border rounded px-1 py-0.5 bg-transparent"
            >
              <option value="english">english</option>
              <option value="hindi">hindi</option>
              <option value="hinglish">hinglish</option>
            </select>
            <select
              aria-label="Humor level"
              value={identity.humorLevel}
              onChange={(e) => setIdentity({ ...identity, humorLevel: e.target.value as LucusIdentity['humorLevel'] })}
              className="border rounded px-1 py-0.5 bg-transparent"
            >
              <option value="none">no humor</option>
              <option value="subtle">subtle humor</option>
              <option value="moderate">moderate humor</option>
            </select>
            <select
              aria-label="Emoji level"
              value={identity.emojiLevel}
              onChange={(e) => setIdentity({ ...identity, emojiLevel: e.target.value as LucusIdentity['emojiLevel'] })}
              className="border rounded px-1 py-0.5 bg-transparent"
            >
              <option value="disabled">no emoji</option>
              <option value="minimal">minimal emoji</option>
              <option value="moderate">moderate emoji</option>
              <option value="expressive">expressive emoji</option>
            </select>
            <label className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={identity.proactiveSuggestions}
                onChange={(e) => setIdentity({ ...identity, proactiveSuggestions: e.target.checked })}
              />
              Proactive
            </label>
            <button type="button" onClick={handleSave} disabled={saving} className="border px-1.5 py-0.5 rounded">
              Save Identity
            </button>
            <button type="button" onClick={handleReset} disabled={saving} className="border px-1.5 py-0.5 rounded">
              Restore Defaults
            </button>
          </>
        )}
        {notice && <span className="text-green-600">{notice}</span>}
        {error && <span role="alert" className="text-red-500">{error}</span>}
      </div>
    </div>
  );
}

export function LucusConversationPanel() {
  const [conversations, setConversations] = useState<LucusConversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<LucusConversationMessage[]>([]);
  const [search, setSearch] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadList = async (archived = showArchived) => {
    setLoading(true);
    try {
      const list = search.trim()
        ? await searchLucusConversations(search.trim())
        : await fetchLucusConversations(archived);
      setConversations(list);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load conversations');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadList();
  }, [showArchived]);

  const handleSelect = async (id: string) => {
    setActiveId(id);
    setMessages([]);
    try {
      const detail = await fetchLucusConversationDetail(id);
      setMessages(detail.messages);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load messages');
    }
  };

  const handleNew = async () => {
    try {
      const created = await createLucusConversation('New conversation');
      await loadList();
      await handleSelect(created.id);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to create conversation');
    }
  };

  const handleRename = async (id: string, currentTitle: string) => {
    const next = window.prompt('Rename conversation:', currentTitle);
    if (!next || !next.trim()) return;
    try {
      await updateLucusConversation(id, { title: next.trim() });
      await loadList();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to rename conversation');
    }
  };

  const handleToggleArchive = async (c: LucusConversation) => {
    try {
      await updateLucusConversation(c.id, { status: c.status === 'archived' ? 'active' : 'archived' });
      await loadList();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to update conversation');
    }
  };

  const handleDelete = async (id: string) => {
    if (!window.confirm('Delete this conversation? Permanent memories will NOT be deleted.')) return;
    try {
      await deleteLucusConversation(id);
      if (activeId === id) {
        setActiveId(null);
        setMessages([]);
      }
      await loadList();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to delete conversation');
    }
  };

  return (
    <div data-testid="lucus-conversation-panel" className="text-xs px-3 py-1 border-t space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Conversations</span>
        <button type="button" onClick={handleNew} className="border px-1.5 py-0.5 rounded">New</button>
        <input
          aria-label="Search conversations"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search history..."
          className="border rounded px-1 py-0.5 bg-transparent"
        />
        <button type="button" onClick={() => void loadList()} className="border px-1.5 py-0.5 rounded">Search</button>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
          Archived
        </label>
        {loading && <span className="opacity-60">Loading…</span>}
      </div>
      {error && <span role="alert" className="text-red-500">{error}</span>}
      {conversations.length === 0 && !loading && <div className="opacity-60">No conversations yet.</div>}
      <ul className="space-y-0.5">
        {conversations.map((c) => (
          <li key={c.id} className={`flex flex-wrap items-center gap-2 ${activeId === c.id ? 'font-semibold' : ''}`}>
            <button type="button" onClick={() => void handleSelect(c.id)} className="underline">
              {c.title} {c.status === 'archived' ? '(archived)' : ''}
            </button>
            <button type="button" onClick={() => void handleRename(c.id, c.title)}>Rename</button>
            <button type="button" onClick={() => void handleToggleArchive(c)}>
              {c.status === 'archived' ? 'Restore' : 'Archive'}
            </button>
            <button type="button" onClick={() => void handleDelete(c.id)} className="text-red-600">Delete</button>
          </li>
        ))}
      </ul>
      {activeId && messages.length > 0 && (
        <div data-testid="lucus-conversation-messages" className="border rounded p-1.5 space-y-0.5 opacity-90">
          {messages.map((m) => (
            <div key={m.id}>
              <span className="font-medium">{m.role}:</span> {m.content}
              {m.incomplete && <span className="text-amber-600"> (incomplete)</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function LucusSpecialistsPanel() {
  const [specialists, setSpecialists] = useState<LucusSpecialist[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      const list = await fetchLucusSpecialists();
      setSpecialists(list);
      setError(null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load specialists');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleToggle = async (s: LucusSpecialist) => {
    try {
      await toggleLucusSpecialist(s.specialistId, !s.enabled);
      await load();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to toggle specialist');
    }
  };

  return (
    <div data-testid="lucus-specialists-panel" className="text-xs px-3 py-1 border-t space-y-1">
      <div className="font-medium">Specialist Agents</div>
      {error && <span role="alert" className="text-red-500">{error}</span>}
      <div className="flex flex-wrap gap-2">
        {specialists.map((s) => (
          <button
            key={s.specialistId}
            type="button"
            onClick={() => void handleToggle(s)}
            className="border px-1.5 py-0.5 rounded"
            title={s.description}
          >
            {s.name}: {s.enabled ? 'ON' : 'OFF'}
          </button>
        ))}
      </div>
    </div>
  );
}

export function LucusPanel() {
  const [activeTab, setActiveTab] = useState<LucusWorkspaceTabId>('dashboard');

  return (
    <LucusWorkspaceShell
      activeTab={activeTab}
      onTabChange={setActiveTab}
      tabs={[
        {
          id: 'dashboard',
          label: 'Dashboard',
          description: 'Overview, models & chat',
          content: (
            <div>
              <LucusGlobalDashboard onNavigate={setActiveTab} />
              <LucusStatusBar />
              <LucusSystemSafetySection />
              <LucusConversationPanel />
            </div>
          ),
        },
        {
          id: 'voice',
          label: 'Voice & PTT',
          description: 'Push-to-talk & speech',
          content: (
            <div>
              <PttButton />
              <LucusVoiceConversationSection />
            </div>
          ),
        },
        {
          id: 'vision',
          label: 'Vision & OCR',
          description: 'Screen & image analysis',
          content: <LucusVisionSection />,
        },
        {
          id: 'memory',
          label: 'Memory & Identity',
          description: 'Persistent memory & persona',
          content: (
            <div>
              <LucusMemoryPanel />
              <LucusIdentityEditor />
            </div>
          ),
        },
        {
          id: 'agents',
          label: 'Agents & Capabilities',
          description: 'Specialists & skills',
          content: (
            <div>
              <LucusSpecialistsPanel />
              <LucusCapabilitiesSection />
            </div>
          ),
        },
        {
          id: 'automation',
          label: 'PC Automation',
          description: 'Background control & workflows',
          content: (
            <div>
              <LucusPCControlWorkspace />
              <LucusControlCenter />
            </div>
          ),
        },
        {
          id: 'connectors',
          label: 'Connectors',
          description: 'OAuth & external accounts',
          content: <LucusConnectorHub />,
        },
        {
          id: 'proactive',
          label: 'Proactive Hub',
          description: 'Scheduler & notifications',
          content: <LucusProactiveHub />,
        },
      ]}
    />
  );
}
