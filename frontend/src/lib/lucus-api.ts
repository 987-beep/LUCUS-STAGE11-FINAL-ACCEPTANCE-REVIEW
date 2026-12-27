/**
 * Stage 4.6: Authenticated API client for /v1/lucus/* endpoints.
 */

import { apiFetch } from './api';
import type { LucusSystemStatus } from './lucus-status';

export interface LucusMemoryItem {
  id: number;
  content: string;
  provenance: 'user_explicit' | 'session_summary';
  created_at: string;
  updated_at: string;
}

export async function fetchLucusStatus(): Promise<LucusSystemStatus> {
  const res = await apiFetch('/v1/lucus/status');
  if (!res.ok) throw new Error(`Failed to fetch status: ${res.status}`);
  return res.json();
}

export async function activateLucusModel(
  model: string,
  modelFootprintBytes = 2 * 1024 ** 3,
  numCtx = 2048,
): Promise<{ activeModel: string; lifecycleState: string }> {
  const res = await apiFetch('/v1/lucus/model/activate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model,
      model_footprint_bytes: modelFootprintBytes,
      num_ctx: numCtx,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Model activation failed');
  }
  return res.json();
}

export async function fetchLucusMemories(): Promise<LucusMemoryItem[]> {
  const res = await apiFetch('/v1/lucus/memory');
  if (!res.ok) throw new Error('Failed to load memories');
  return res.json();
}

export async function createLucusMemory(content: string): Promise<{ id: number }> {
  const res = await apiFetch('/v1/lucus/memory', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, provenance: 'user_explicit' }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Failed to save memory');
  }
  return res.json();
}

export async function editLucusMemory(id: number, content: string): Promise<void> {
  const res = await apiFetch(`/v1/lucus/memory/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content }),
  });
  if (!res.ok) throw new Error('Failed to update memory');
}

export async function deleteLucusMemory(id: number): Promise<void> {
  const res = await apiFetch(`/v1/lucus/memory/${id}`, { method: 'DELETE' });
  if (!res.ok) throw new Error('Failed to delete memory');
}

export async function unloadLucusModel(): Promise<{ activeModel: string | null; lifecycleState: string }> {
  const res = await apiFetch('/v1/lucus/model/unload', { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Model unload failed');
  }
  return res.json();
}

export async function transcribeLucusAudio(
  audio: Blob,
  filename = 'recording.webm',
): Promise<{ text: string; autoSubmitted: boolean }> {
  const form = new FormData();
  form.append('file', audio, filename);
  const res = await apiFetch('/v1/lucus/ptt/transcribe', {
    method: 'POST',
    body: form,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Transcription failed: ${res.status}`);
  }
  return res.json();
}

export async function exportLucusMemories(): Promise<LucusMemoryItem[]> {
  const res = await apiFetch('/v1/lucus/memory/export');
  if (!res.ok) throw new Error('Failed to export memories');
  return res.json();
}

export interface LucusDiagnostics {
  pythonVersion: string;
  os: string;
  cpuCoresPhysical: number;
  cpuCoresLogical: number;
  totalRamMb: number;
  availableRamMb: number;
  localOnlyInference: boolean;
  activeModel: string | null;
  lifecycleState: string;
  espeakAvailable: boolean;
  emergencyStop: boolean;
  skillCount: number;
}

export interface LucusSkillItem {
  name: string;
  description: string;
  version: string;
  category: string;
  trustedBuiltin: boolean;
  requiredPermissions: string[];
  enabled: boolean;
}

export async function fetchLucusDiagnostics(): Promise<LucusDiagnostics> {
  const res = await apiFetch('/v1/lucus/diagnostics');
  if (!res.ok) throw new Error('Failed to fetch diagnostics');
  return res.json();
}

export async function triggerEmergencyStop(): Promise<{ emergencyStop: boolean }> {
  const res = await apiFetch('/v1/lucus/pc/emergency-stop', { method: 'POST' });
  if (!res.ok) throw new Error('Failed to trigger emergency stop');
  return res.json();
}

export async function resetEmergencyStop(): Promise<{ emergencyStop: boolean }> {
  const res = await apiFetch('/v1/lucus/pc/reset', { method: 'POST' });
  if (!res.ok) throw new Error('Failed to reset emergency stop');
  return res.json();
}

export async function fetchLucusSkills(): Promise<LucusSkillItem[]> {
  const res = await apiFetch('/v1/lucus/skills');
  if (!res.ok) throw new Error('Failed to load skills');
  return res.json();
}

export async function toggleLucusSkill(name: string, enabled: boolean): Promise<{ name: string; enabled: boolean }> {
  const res = await apiFetch(`/v1/lucus/skills/${encodeURIComponent(name)}/toggle?enabled=${enabled}`, {
    method: 'POST',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Failed to toggle skill');
  }
  return res.json();
}

export interface LucusAppAdapter {
  adapterId: string;
  version: string;
  windowClass: string;
  supportedOperations: string[];
  requiredPermissions: string[];
  backgroundSafe: boolean;
  healthy: boolean;
  compatibilityStatus: string;
}

export async function fetchLucusAdapters(): Promise<LucusAppAdapter[]> {
  const res = await apiFetch('/v1/lucus/pc/adapters');
  if (!res.ok) throw new Error('Failed to load adapters');
  return res.json();
}

export type LucusOperationState =
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancellation_requested'
  | 'cancelled'
  | 'timed_out'
  | 'interrupted';

export interface LucusOperationRecord {
  operationId: string;
  sessionId: string | null;
  adapterId: string;
  hwnd: number;
  operation: string;
  state: LucusOperationState;
  dispatchedToOs: boolean;
  cancellable: boolean;
  detail: string;
  errorCode: string | null;
  createdAt: string;
  updatedAt: string;
}

export async function fetchLucusOperations(): Promise<LucusOperationRecord[]> {
  const res = await apiFetch('/v1/lucus/pc/operations');
  if (!res.ok) throw new Error('Failed to load operations');
  return res.json();
}

export async function cancelLucusOperation(operationId: string): Promise<LucusOperationRecord> {
  const res = await apiFetch(`/v1/lucus/pc/operations/${encodeURIComponent(operationId)}/cancel`, {
    method: 'POST',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Failed to cancel operation');
  }
  return res.json();
}

export interface LucusModelInventoryItem {
  filename: string;
  sizeBytes: number;
  sizeGib: number;
  family: string;
  parameterCount: string | null;
  quantization: string;
  architecture: string;
  contextLength: number | null;
  category: string;
  metadataStatus: string;
  runtimeCompatibility: string;
  benchmarked: boolean;
}

export interface LucusModelInventoryResponse {
  directory: string;
  exists: boolean;
  recommendedPrimary: string;
  recommendationStatus: string;
  models: LucusModelInventoryItem[];
}

export type LucusRuntimeState =
  | 'not_installed'
  | 'ready'
  | 'starting'
  | 'loading_model'
  | 'active'
  | 'unloading'
  | 'failed'
  | 'stopped';

export interface LucusRuntimeStatus {
  runtimeName: string;
  installed: boolean;
  executable: string;
  state: LucusRuntimeState;
  pid: number | null;
  activeModel: string | null;
  lastError: string | null;
  rssMb: number | null;
  lifecycleState: string;
  availableRamMb: number;
}

export async function fetchLucusRuntimeStatus(): Promise<LucusRuntimeStatus> {
  const res = await apiFetch('/v1/lucus/runtime/status');
  if (!res.ok) throw new Error('Failed to load runtime status');
  return res.json();
}

export interface LucusIdentity {
  schemaVersion: number;
  assistantName: string;
  displayName: string;
  description: string;
  role: string;
  tone: 'friendly' | 'casual' | 'professional' | 'calm';
  traits: string[];
  humorLevel: 'none' | 'subtle' | 'moderate';
  responseLength: 'concise' | 'balanced' | 'detailed';
  directness: 'direct' | 'balanced' | 'gentle';
  formality: 'casual' | 'neutral' | 'formal';
  explanationDepth: 'brief' | 'balanced' | 'deep';
  useExamples: boolean;
  defaultLanguage: 'english' | 'hindi' | 'hinglish';
  autoMatchLanguage: boolean;
  emojiLevel: 'disabled' | 'minimal' | 'moderate' | 'expressive';
  greetingStyle: 'warm' | 'brief' | 'none';
  proactiveSuggestions: boolean;
  explainTechnicalTerms: boolean;
}

export interface LucusProjectItem {
  id: number;
  name: string;
  description: string;
  objectives: string;
  status: string;
  startedAt: string;
  lastActivityAt: string;
}

export interface LucusTaskItem {
  id: number;
  projectId: number | null;
  title: string;
  description: string;
  priority: string;
  status: string;
  dependsOn: number[];
  notes: string;
  verifiedCompleted: boolean;
  createdAt: string;
  updatedAt: string;
}

export async function archiveLucusMemory(id: number): Promise<void> {
  const res = await apiFetch(`/v1/lucus/memory/${id}/archive`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to archive memory');
}

export async function restoreLucusMemory(id: number): Promise<void> {
  const res = await apiFetch(`/v1/lucus/memory/${id}/restore`, { method: 'POST' });
  if (!res.ok) throw new Error('Failed to restore memory');
}

export async function fetchLucusProjects(): Promise<LucusProjectItem[]> {
  const res = await apiFetch('/v1/lucus/projects');
  if (!res.ok) throw new Error('Failed to load projects');
  return res.json();
}

export async function fetchLucusTasks(projectId?: number): Promise<LucusTaskItem[]> {
  const q = projectId !== undefined ? `?project_id=${projectId}` : '';
  const res = await apiFetch(`/v1/lucus/tasks${q}`);
  if (!res.ok) throw new Error('Failed to load tasks');
  return res.json();
}

export interface LucusSpecialist {
  specialistId: string;
  name: string;
  description: string;
  responsibilities: string[];
  capabilities: string[];
  requiredPermissions: string[];
  risk: string;
  enabled: boolean;
  available: boolean;
  timeoutS: number;
}

export async function fetchLucusSpecialists(): Promise<LucusSpecialist[]> {
  const res = await apiFetch('/v1/lucus/specialists');
  if (!res.ok) throw new Error('Failed to load specialists');
  return res.json();
}

export async function toggleLucusSpecialist(
  specialistId: string,
  enabled: boolean,
): Promise<LucusSpecialist> {
  const res = await apiFetch(
    `/v1/lucus/specialists/${encodeURIComponent(specialistId)}/toggle?enabled=${enabled}`,
    { method: 'POST' },
  );
  if (!res.ok) throw new Error('Failed to toggle specialist');
  return res.json();
}

export interface LucusConversation {
  id: string;
  title: string;
  status: 'active' | 'archived';
  modelId: string;
  createdAt: string;
  updatedAt: string;
}

export interface LucusConversationMessage {
  id: number;
  conversationId: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  modelId: string;
  workflowId: string | null;
  incomplete: boolean;
  createdAt: string;
}

export async function fetchLucusConversations(includeArchived = false): Promise<LucusConversation[]> {
  const res = await apiFetch(`/v1/lucus/conversations?include_archived=${includeArchived}`);
  if (!res.ok) throw new Error('Failed to load conversations');
  return res.json();
}

export async function createLucusConversation(title = 'New conversation'): Promise<LucusConversation> {
  const res = await apiFetch('/v1/lucus/conversations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error('Failed to create conversation');
  return res.json();
}

export async function fetchLucusConversationDetail(
  id: string,
): Promise<LucusConversation & { messages: LucusConversationMessage[] }> {
  const res = await apiFetch(`/v1/lucus/conversations/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error('Failed to load conversation');
  return res.json();
}

export async function updateLucusConversation(
  id: string,
  updates: { title?: string; status?: 'active' | 'archived' },
): Promise<void> {
  const res = await apiFetch(`/v1/lucus/conversations/${encodeURIComponent(id)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
  if (!res.ok) throw new Error('Failed to update conversation');
}

export async function deleteLucusConversation(id: string): Promise<void> {
  const res = await apiFetch(`/v1/lucus/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error('Failed to delete conversation');
}

export async function searchLucusConversations(q: string): Promise<LucusConversation[]> {
  const res = await apiFetch(`/v1/lucus/conversations/search?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error('Failed to search conversations');
  return res.json();
}

export interface LucusToolDefinition {
  toolId: string;
  displayName: string;
  description: string;
  category: string;
  requiredPermissions: string[];
  risk: string;
  available: boolean;
  timeoutS: number;
}

export interface LucusWorkflowRecord {
  workflowId: string;
  intent: string;
  state: string;
  memoryUsed: boolean;
  selectedCapability: string;
  steps: { stepIndex: number; toolId: string; status: string; output: string; error: string | null }[];
  response: string;
  error: string | null;
  createdAt: string;
}

export async function fetchLucusTools(): Promise<LucusToolDefinition[]> {
  const res = await apiFetch('/v1/lucus/tools');
  if (!res.ok) throw new Error('Failed to load tools');
  return res.json();
}

export async function sendOrchestratorChat(
  message: string,
  explicitlyApproved = false,
): Promise<LucusWorkflowRecord> {
  const res = await apiFetch('/v1/lucus/orchestrator/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, explicitly_approved: explicitlyApproved }),
  });
  if (!res.ok) throw new Error('Orchestrator chat failed');
  return res.json();
}

export async function fetchLucusWorkflows(): Promise<LucusWorkflowRecord[]> {
  const res = await apiFetch('/v1/lucus/workflows');
  if (!res.ok) throw new Error('Failed to load workflows');
  return res.json();
}

export async function fetchLucusIdentity(): Promise<LucusIdentity> {
  const res = await apiFetch('/v1/lucus/identity');
  if (!res.ok) throw new Error('Failed to load assistant identity');
  return res.json();
}

export async function saveLucusIdentity(identity: Partial<LucusIdentity>): Promise<LucusIdentity> {
  const res = await apiFetch('/v1/lucus/identity', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(identity),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'Failed to save assistant identity');
  }
  return res.json();
}

export async function resetLucusIdentity(): Promise<LucusIdentity> {
  const res = await apiFetch('/v1/lucus/identity/reset', { method: 'POST' });
  if (!res.ok) throw new Error('Failed to reset assistant identity');
  return res.json();
}

export interface LucusPrimaryModel {
  modelId: string;
  modelPath: string;
  runtime: string;
  ctxSize: number;
  threads: number;
  batchSize: number;
  enableThinking: boolean;
  lastActivatedAt: string | null;
  exists: boolean;
  sizeBytes: number;
  sizeGib: number;
  active: boolean;
  lifecycleState: string;
  availableRamMb?: number;
}

export async function fetchLucusPrimaryModel(): Promise<LucusPrimaryModel> {
  const res = await apiFetch('/v1/lucus/models/primary');
  if (!res.ok) throw new Error('Failed to load primary model');
  return res.json();
}

export async function switchLucusPrimaryModel(
  modelId: string,
  ctxSize = 1024,
  enableThinking = false,
): Promise<LucusPrimaryModel> {
  const res = await apiFetch('/v1/lucus/models/primary/switch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model_id: modelId,
      ctx_size: ctxSize,
      enable_thinking: enableThinking,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to switch primary model: ${res.status}`);
  }
  return res.json();
}

export async function fetchLucusModelInventory(): Promise<LucusModelInventoryResponse> {
  const res = await apiFetch('/v1/lucus/models/inventory');
  if (!res.ok) throw new Error('Failed to load model inventory');
  return res.json();
}

export async function executeLucusAdapter(
  adapterId: string,
  hwnd: number,
  operation: string,
  params: Record<string, unknown> = {},
  explicitlyApproved = false,
  options?: { sessionId?: string; approvalId?: string; timeoutS?: number; idempotencyKey?: string },
): Promise<{
  ok: boolean;
  operationId: string;
  state: LucusOperationState;
  dispatchedToOs: boolean;
  cancellable: boolean;
  adapterId: string;
  operation: string;
  detail: string;
  backgroundSafe: boolean;
}> {
  const res = await apiFetch('/v1/lucus/pc/adapters/execute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      adapter_id: adapterId,
      hwnd,
      operation,
      params,
      explicitly_approved: explicitlyApproved,
      session_id: options?.sessionId,
      approval_id: options?.approvalId,
      timeout_s: options?.timeoutS,
      idempotency_key: options?.idempotencyKey,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Adapter execution failed: ${res.status}`);
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Milestone 5.9B: Unified Capabilities & Plugin Ecosystem API
// ---------------------------------------------------------------------------

export interface LucusCapability {
  id: string;
  name: string;
  version: string;
  description: string;
  category: string;
  author: string;
  source: string;
  entry_point: string;
  kind: 'builtin_skill' | 'local_skill' | 'adapter' | 'specialist' | 'external_plugin';
  required_permissions: string[];
  granted_permissions: string[];
  config_schema: Record<string, unknown>;
  config: Record<string, unknown>;
  dependencies: string[];
  enabled: boolean;
  trust_status: 'trusted_builtin' | 'untrusted_local' | 'external_unverified';
  compatibility: string;
  installed_at: number;
}

export interface LucusCapabilityAuditEntry {
  timestamp: number;
  action: string;
  capabilityId: string;
  actor: string;
  detail: string;
}

export interface LucusCapabilityHistoryEntry {
  timestamp: number;
  capabilityId: string;
  status: string;
  detail: string;
}

export async function fetchLucusCapabilities(): Promise<LucusCapability[]> {
  const res = await apiFetch('/v1/lucus/capabilities');
  if (!res.ok) throw new Error(`Failed to fetch capabilities: ${res.status}`);
  return res.json();
}

export async function toggleLucusCapability(capId: string, enabled: boolean): Promise<LucusCapability> {
  const res = await apiFetch(
    `/v1/lucus/capabilities/${encodeURIComponent(capId)}/toggle?enabled=${enabled}`,
    { method: 'POST' },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Toggle failed: ${res.status}`);
  }
  return res.json();
}

export async function setLucusCapabilityPermission(
  capId: string,
  permission: string,
  grant: boolean,
): Promise<LucusCapability> {
  const res = await apiFetch(`/v1/lucus/capabilities/${encodeURIComponent(capId)}/permissions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ permission, grant }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Permission update failed: ${res.status}`);
  }
  return res.json();
}

export async function updateLucusCapabilityConfig(
  capId: string,
  config: Record<string, unknown>,
): Promise<LucusCapability> {
  const res = await apiFetch(`/v1/lucus/capabilities/${encodeURIComponent(capId)}/config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ config }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Config update failed: ${res.status}`);
  }
  return res.json();
}

export async function installLucusCapabilityArchive(archivePath: string): Promise<LucusCapability> {
  const res = await apiFetch('/v1/lucus/capabilities/install-archive', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ archive_path: archivePath }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Install failed: ${res.status}`);
  }
  return res.json();
}

export async function uninstallLucusCapability(capId: string): Promise<{ ok: boolean; id: string }> {
  const res = await apiFetch(`/v1/lucus/capabilities/${encodeURIComponent(capId)}`, {
    method: 'DELETE',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Uninstall failed: ${res.status}`);
  }
  return res.json();
}

export async function fetchLucusCapabilityAudit(): Promise<LucusCapabilityAuditEntry[]> {
  const res = await apiFetch('/v1/lucus/capabilities/audit');
  if (!res.ok) throw new Error(`Failed to fetch audit log: ${res.status}`);
  return res.json();
}

export async function fetchLucusCapabilityHistory(): Promise<LucusCapabilityHistoryEntry[]> {
  const res = await apiFetch('/v1/lucus/capabilities/history');
  if (!res.ok) throw new Error(`Failed to fetch execution history: ${res.status}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Milestone 6.0D: Local-Only Voice Assistant API
// ---------------------------------------------------------------------------

export interface LucusAudioDevice {
  id: number;
  name: string;
  maxInputChannels: number;
  maxOutputChannels: number;
  defaultSampleRate: number;
}

export interface LucusVoiceDevices {
  available: boolean;
  reason: string;
  inputs: LucusAudioDevice[];
  outputs: LucusAudioDevice[];
}

export async function fetchLucusVoiceStatus(): Promise<Record<string, unknown>> {
  const res = await apiFetch('/v1/lucus/voice/status');
  if (!res.ok) throw new Error(`Failed to fetch voice status: ${res.status}`);
  return res.json();
}

export async function fetchLucusVoiceDevices(): Promise<LucusVoiceDevices> {
  const res = await apiFetch('/v1/lucus/voice/devices');
  if (!res.ok) throw new Error(`Failed to fetch audio devices: ${res.status}`);
  return res.json();
}

export async function interruptLucusVoice(): Promise<{ interrupted: boolean }> {
  const res = await apiFetch('/v1/lucus/voice/interrupt', { method: 'POST' });
  if (!res.ok) throw new Error(`Voice interrupt failed: ${res.status}`);
  return res.json();
}

export async function uploadLucusVoiceForTranscription(
  audio: Blob,
  language = 'auto',
): Promise<{ ok: boolean; transcript: string; autoSubmitted: boolean; detail?: string }> {
  const form = new FormData();
  form.append('file', audio, 'recording.wav');
  const res = await apiFetch(
    `/v1/lucus/voice/transcribe-upload?language=${encodeURIComponent(language)}`,
    { method: 'POST', body: form },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Transcription failed: ${res.status}`);
  }
  return res.json();
}

// ---------------------------------------------------------------------------
// Milestone 6.1C: Local-Only Vision & Screen Understanding API
// ---------------------------------------------------------------------------

export interface LucusVisionStatus {
  provider: string;
  localOnly: boolean;
  cloudFallbackAllowed: boolean;
  selectedPair: string;
  availablePairs: string[];
  ready: boolean;
  missingPaths: string[];
}

export interface LucusMonitor {
  index: number;
  width: number;
  height: number;
  left: number;
  top: number;
}

export async function fetchLucusVisionStatus(): Promise<LucusVisionStatus> {
  const res = await apiFetch('/v1/lucus/vision/status');
  if (!res.ok) throw new Error(`Failed to fetch vision status: ${res.status}`);
  return res.json();
}

export async function fetchLucusVisionMonitors(): Promise<{ available: boolean; monitors: LucusMonitor[] }> {
  const res = await apiFetch('/v1/lucus/vision/monitors');
  if (!res.ok) throw new Error(`Failed to fetch monitors: ${res.status}`);
  return res.json();
}

export async function analyzeLucusVisionUpload(
  image: File | Blob,
  prompt: string,
): Promise<{ ok: boolean; response: string; untrustedContent: boolean; elapsedMs?: number; detail?: string }> {
  const form = new FormData();
  form.append('file', image, 'image.png');
  const res = await apiFetch(
    `/v1/lucus/vision/analyze-upload?prompt=${encodeURIComponent(prompt)}`,
    { method: 'POST', body: form },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Vision analysis failed: ${res.status}`);
  }
  return res.json();
}

export async function cancelLucusVision(): Promise<{ cancelled: boolean }> {
  const res = await apiFetch('/v1/lucus/vision/cancel', { method: 'POST' });
  if (!res.ok) throw new Error(`Vision cancel failed: ${res.status}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Stage 7: Unified PC Intelligence, Discovery, Planning & Workflows API
// ---------------------------------------------------------------------------

export interface LucusRunningWindow {
  hwnd: number;
  pid: number;
  exe: string;
  title: string;
  visible: boolean;
}

export interface LucusActionPlan {
  plan_id: string;
  request: string;
  target_app: string;
  target_hwnd: number;
  adapter_id: string;
  operation: string;
  risk: { level: number; label: string; requiresApproval: boolean; blocked: boolean };
  status: string;
  verification_strategy: string;
}

export async function fetchLucusRunningApps(): Promise<LucusRunningWindow[]> {
  const res = await apiFetch('/v1/lucus/pc/apps/running');
  if (!res.ok) throw new Error(`Failed to list running apps: ${res.status}`);
  return res.json();
}

export async function createLucusActionPlan(payload: {
  request: string;
  target_app: string;
  target_hwnd: number;
  adapter_id: string;
  operation: string;
  params?: Record<string, unknown>;
}): Promise<LucusActionPlan> {
  const res = await apiFetch('/v1/lucus/pc/plan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Plan creation failed: ${res.status}`);
  }
  return res.json();
}

export interface LucusWorkflow {
  workflowId: string;
  name: string;
  status: string;
  currentStep: number;
  totalSteps: number;
  steps: Array<{
    index: number;
    adapterId: string;
    operation: string;
    targetHwnd: number;
    status: string;
    verificationStatus: string;
    detail: string;
  }>;
}

export async function fetchLucusPcWorkflows(): Promise<LucusWorkflow[]> {
  const res = await apiFetch('/v1/lucus/pc/workflows');
  if (!res.ok) throw new Error(`Failed to list workflows: ${res.status}`);
  return res.json();
}

export async function createLucusPcWorkflow(name: string, steps: Array<Record<string, unknown>>): Promise<LucusWorkflow> {
  const res = await apiFetch('/v1/lucus/pc/workflows', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, steps }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Workflow creation failed: ${res.status}`);
  }
  return res.json();
}

export async function cancelLucusPcWorkflow(wfId: string): Promise<LucusWorkflow> {
  const res = await apiFetch(`/v1/lucus/pc/workflows/${encodeURIComponent(wfId)}/cancel`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Workflow cancel failed: ${res.status}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Stage 8: External Connector Ecosystem & Account Hub API
// ---------------------------------------------------------------------------

export interface LucusConnectorProvider {
  id: string;
  name: string;
  category: string;
  description: string;
  authMethods: string[];
  enabledByDefault: boolean;
  tools: Record<string, { permission: string; risk: string; costly: boolean }>;
}

export interface LucusConnectedAccount {
  account_id: string;
  provider_id: string;
  owner: string;
  label: string;
  account_identity: string;
  auth_method: string;
  granted_permissions: string[];
  enabled_tools: string[];
  state: 'connected' | 'expired' | 'revoked' | 'error';
}

export async function fetchLucusConnectorCatalog(): Promise<LucusConnectorProvider[]> {
  const res = await apiFetch('/v1/lucus/connectors/catalog');
  if (!res.ok) throw new Error(`Failed to fetch connector catalog: ${res.status}`);
  return res.json();
}

export async function fetchLucusConnectorAccounts(): Promise<LucusConnectedAccount[]> {
  const res = await apiFetch('/v1/lucus/connectors/accounts');
  if (!res.ok) throw new Error(`Failed to fetch connected accounts: ${res.status}`);
  return res.json();
}

export async function connectLucusAccount(payload: {
  provider_id: string;
  label: string;
  account_identity: string;
  auth_method: string;
  secret: string;
}): Promise<LucusConnectedAccount> {
  const res = await apiFetch('/v1/lucus/connectors/accounts/connect', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Connection failed: ${res.status}`);
  }
  return res.json();
}

export async function revokeLucusAccount(accountId: string): Promise<LucusConnectedAccount> {
  const res = await apiFetch(`/v1/lucus/connectors/accounts/${encodeURIComponent(accountId)}/revoke`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Revoke failed: ${res.status}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Stage 9: Proactive Intelligence, Scheduler & Notifications API
// ---------------------------------------------------------------------------

export interface LucusProactiveStatus {
  config: {
    enabled: boolean;
    paused: boolean;
    profile: string;
    quiet_hours_start: number;
    quiet_hours_end: number;
    min_interval_s: number;
    allow_connector_checks: boolean;
  };
  activeJobs: number;
  pendingSuggestions: number;
  unreadNotifications: number;
  pendingEvents: number;
  sufficientRam: boolean;
  workerRunning?: boolean;
  emergencyStopTriggered?: boolean;
  lastResourcePauseReason?: string | null;
}

export interface LucusScheduledJob {
  job_id: string;
  name: string;
  handler: string;
  recurrence: string;
  interval_s: number;
  status: string;
}

export interface LucusProactiveSuggestion {
  suggestion_id: string;
  title: string;
  explanation: string;
  priority: string;
  source: string;
  status: string;
  requires_approval: number | boolean;
}

export interface LucusProactiveNotification {
  notification_id: string;
  title: string;
  message: string;
  priority: string;
  source: string;
  status: string;
}

export interface LucusProactiveHistoryItem {
  history_id: string;
  job_id: string;
  status: string;
  detail: string;
  ran_at: number;
}

export async function fetchLucusProactiveStatus(): Promise<LucusProactiveStatus> {
  const res = await apiFetch('/v1/lucus/proactive/status');
  if (!res.ok) throw new Error(`Failed to fetch proactive status: ${res.status}`);
  return res.json();
}

export async function updateLucusProactiveConfig(payload: {
  enabled?: boolean;
  paused?: boolean;
  profile?: string;
  quiet_hours_start?: number;
  quiet_hours_end?: number;
  min_interval_s?: number;
  allow_connector_checks?: boolean;
}): Promise<LucusProactiveStatus['config']> {
  const res = await apiFetch('/v1/lucus/proactive/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to update proactive config: ${res.status}`);
  return res.json();
}

export async function fetchLucusScheduledJobs(): Promise<LucusScheduledJob[]> {
  const res = await apiFetch('/v1/lucus/proactive/jobs');
  if (!res.ok) throw new Error(`Failed to fetch scheduled jobs: ${res.status}`);
  return res.json();
}

export async function createLucusScheduledJob(payload: {
  name: string;
  handler: string;
  recurrence: string;
  interval_s: number;
}): Promise<LucusScheduledJob> {
  const res = await apiFetch('/v1/lucus/proactive/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to create job: ${res.status}`);
  }
  return res.json();
}

export async function setLucusScheduledJobStatus(
  jobId: string,
  status: 'active' | 'paused' | 'cancelled',
): Promise<LucusScheduledJob> {
  const res = await apiFetch(`/v1/lucus/proactive/jobs/${encodeURIComponent(jobId)}/status?status=${encodeURIComponent(status)}`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Failed to update job status: ${res.status}`);
  return res.json();
}

export async function fetchLucusProactiveSuggestions(): Promise<LucusProactiveSuggestion[]> {
  const res = await apiFetch('/v1/lucus/proactive/suggestions');
  if (!res.ok) throw new Error(`Failed to fetch suggestions: ${res.status}`);
  return res.json();
}

export async function actOnLucusProactiveSuggestion(
  suggestionId: string,
  action: 'accept' | 'snooze' | 'dismiss',
): Promise<{ suggestionId: string; status: string }> {
  const res = await apiFetch(`/v1/lucus/proactive/suggestions/${encodeURIComponent(suggestionId)}/${action}`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Failed to update suggestion: ${res.status}`);
  return res.json();
}

export async function fetchLucusProactiveNotifications(): Promise<LucusProactiveNotification[]> {
  const res = await apiFetch('/v1/lucus/proactive/notifications');
  if (!res.ok) throw new Error(`Failed to fetch notifications: ${res.status}`);
  return res.json();
}

export async function actOnLucusProactiveNotification(
  notificationId: string,
  action: 'read' | 'snooze' | 'dismiss',
): Promise<{ notificationId: string; status: string }> {
  const res = await apiFetch(`/v1/lucus/proactive/notifications/${encodeURIComponent(notificationId)}/${action}`, {
    method: 'POST',
  });
  if (!res.ok) throw new Error(`Failed to update notification: ${res.status}`);
  return res.json();
}

export async function fetchLucusProactiveHistory(): Promise<LucusProactiveHistoryItem[]> {
  const res = await apiFetch('/v1/lucus/proactive/history');
  if (!res.ok) throw new Error(`Failed to fetch proactive history: ${res.status}`);
  return res.json();
}

// ---------------------------------------------------------------------------
// Stage 10.2 & 10.4: Model Fallback Policy, Backup/Restore, Diagnostics & Companion
// ---------------------------------------------------------------------------

export interface LucusModelPolicy {
  modelId: string;
  modelPath: string;
  runtime: string;
  ctxSize: number;
  exists: boolean;
  sizeGib: number;
  fallbackModelId: string | null;
  fallbackModelPath: string | null;
  fallbackExists: boolean;
  fallbackEnabled: boolean;
  primaryEnabled: boolean;
  selectionStatus: string;
  lastActivationResult: string | null;
  lastFailureReason: string | null;
}

export interface LucusBackupManifest {
  backupId: string;
  label?: string;
  createdAt?: string;
  appVersion?: string;
  schemaVersions?: Record<string, number | null>;
  files?: Array<{ name: string; kind: string; sizeBytes: number; sha256: string }>;
  containsSecrets?: boolean;
  complete?: boolean;
  error?: string;
}

export interface LucusCompanionConfig {
  enabled: boolean;
  paused: boolean;
  visible: boolean;
  reducedMotion: boolean;
}

export async function fetchLucusModelPolicy(): Promise<LucusModelPolicy> {
  const res = await apiFetch('/v1/lucus/model/policy');
  if (!res.ok) throw new Error(`Failed to fetch model policy: ${res.status}`);
  return res.json();
}

export async function updateLucusModelPolicy(payload: {
  fallback_enabled?: boolean;
  primary_enabled?: boolean;
  fallback_model_id?: string;
  fallback_model_path?: string;
}): Promise<LucusModelPolicy> {
  const res = await apiFetch('/v1/lucus/model/policy', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to update model policy: ${res.status}`);
  return res.json();
}

export async function restoreRecommendedModelPolicy(): Promise<LucusModelPolicy> {
  const res = await apiFetch('/v1/lucus/model/policy/restore-recommended', { method: 'POST' });
  if (!res.ok) throw new Error(`Failed to restore recommended policy: ${res.status}`);
  return res.json();
}

export async function activateLucusModelWithPolicy(task = 'chat'): Promise<{
  selectedModel: string;
  role: string;
  status: string;
  fallbackUsed: boolean;
}> {
  const res = await apiFetch('/v1/lucus/model/activate-policy', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ task }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Model policy activation failed: ${res.status}`);
  }
  return res.json();
}

export async function fetchLucusBackups(): Promise<{
  backups: LucusBackupManifest[];
  estimate: { requiredBytes: number; freeBytes: number; sufficientSpace: boolean; files: string[] };
  backupRoot: string;
}> {
  const res = await apiFetch('/v1/lucus/backups');
  if (!res.ok) throw new Error(`Failed to fetch backups: ${res.status}`);
  return res.json();
}

export async function createLucusBackup(label = 'manual'): Promise<LucusBackupManifest> {
  const res = await apiFetch('/v1/lucus/backups', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ label }),
  });
  if (!res.ok) throw new Error(`Failed to create backup: ${res.status}`);
  return res.json();
}

export async function validateLucusBackup(backupId: string): Promise<{
  valid: boolean;
  backupId: string;
  willRestore: string[];
  cannotRestore: string[];
}> {
  const res = await apiFetch(`/v1/lucus/backups/${encodeURIComponent(backupId)}/validate`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Backup validation failed: ${res.status}`);
  }
  return res.json();
}

export async function restoreLucusBackup(backupId: string, confirm: boolean): Promise<{
  restored: boolean;
  backupId: string;
  recoveryBackupId: string;
  files: string[];
}> {
  const res = await apiFetch(`/v1/lucus/backups/${encodeURIComponent(backupId)}/restore`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirm }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Backup restore failed: ${res.status}`);
  }
  return res.json();
}

export async function deleteLucusBackup(backupId: string, confirm: boolean): Promise<{ deleted: boolean }> {
  const res = await apiFetch(`/v1/lucus/backups/${encodeURIComponent(backupId)}?confirm=${confirm}`, {
    method: 'DELETE',
  });
  if (!res.ok) throw new Error(`Failed to delete backup: ${res.status}`);
  return res.json();
}

export async function exportLucusDiagnostics(): Promise<Record<string, unknown>> {
  const res = await apiFetch('/v1/lucus/diagnostics/export');
  if (!res.ok) throw new Error(`Failed to export diagnostics: ${res.status}`);
  return res.json();
}

export async function fetchLucusCompanionConfig(): Promise<LucusCompanionConfig> {
  const res = await apiFetch('/v1/lucus/companion/config');
  if (!res.ok) throw new Error(`Failed to fetch companion config: ${res.status}`);
  return res.json();
}

export async function updateLucusCompanionConfig(
  payload: Partial<LucusCompanionConfig>,
): Promise<LucusCompanionConfig> {
  const res = await apiFetch('/v1/lucus/companion/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Failed to update companion config: ${res.status}`);
  return res.json();
}
