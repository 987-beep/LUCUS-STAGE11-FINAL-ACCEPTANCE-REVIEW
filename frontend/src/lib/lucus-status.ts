/**
 * Stage 4.4: Frontend types and helpers for LUCUS resource, voice, and approval state.
 */

export type ModelLifecycleState =
  | 'IDLE'
  | 'LOADING'
  | 'ACTIVE'
  | 'UNLOADING'
  | 'FAILED';

export type VoiceStatus = 'idle' | 'listening' | 'transcribing' | 'speaking' | 'error';

export interface LucusSystemStatus {
  activeModel: string | null;
  lifecycleState: ModelLifecycleState;
  availableRamMb: number;
  queuedRequests: number;
  voiceStatus: VoiceStatus;
  errorMessage: string | null;
}

export function formatRamStatus(availableRamMb: number): string {
  if (availableRamMb < 0) return 'RAM: unknown';
  const gb = (availableRamMb / 1024).toFixed(1);
  return `${gb} GB free`;
}

export function isInsufficientMemoryError(message: string | null | undefined): boolean {
  return Boolean(message && message.toLowerCase().includes('insufficient ram'));
}
