import { useEffect, useRef, useState } from 'react';
import {
  fetchLucusVoiceDevices,
  fetchLucusVoiceStatus,
  interruptLucusVoice,
  uploadLucusVoiceForTranscription,
  type LucusAudioDevice,
} from '../lib/lucus-api';

const MAX_RECORDING_S = 120;

export interface LucusVoiceConversationSectionProps {
  onSendTranscript?: (text: string) => void | Promise<void>;
}

export function LucusVoiceConversationSection({
  onSendTranscript,
}: LucusVoiceConversationSectionProps) {
  const [devices, setDevices] = useState<LucusAudioDevice[]>([]);
  const [selectedDevice, setSelectedDevice] = useState<string>('');
  const [asrReady, setAsrReady] = useState<boolean>(false);
  const [language, setLanguage] = useState<string>('auto');
  const [recording, setRecording] = useState(false);
  const [elapsedS, setElapsedS] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [transcript, setTranscript] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const timerRef = useRef<number | null>(null);
  const cancelledRef = useRef(false);

  const cleanupMedia = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    mediaRecorderRef.current = null;
    setRecording(false);
  };

  useEffect(() => {
    void (async () => {
      try {
        const [st, devs] = await Promise.all([
          fetchLucusVoiceStatus(),
          fetchLucusVoiceDevices(),
        ]);
        const qwen = st.qwen3Asr as { ready?: boolean } | undefined;
        setAsrReady(Boolean(qwen?.ready));
        setDevices(devs.inputs ?? []);
        if (devs.inputs && devs.inputs.length > 0) {
          setSelectedDevice(String(devs.inputs[0].id));
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Unable to query voice status');
      }
    })();
    return () => {
      cleanupMedia();
    };
  }, []);

  const uploadBlob = async (blob: Blob) => {
    setError(null);
    setNotice(null);
    setTranscribing(true);
    try {
      const res = await uploadLucusVoiceForTranscription(blob, language);
      if (!res.ok) {
        setError(res.detail || 'Transcription failed');
      } else {
        setTranscript(res.transcript || '');
        setNotice('Review or edit the transcript, then press Send.');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setTranscribing(false);
    }
  };

  const handleStartRecording = async () => {
    setError(null);
    setNotice(null);
    cancelledRef.current = false;
    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      setError('Microphone capture is not supported in this environment. Use Upload Audio.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const mr = new MediaRecorder(stream);
      mediaRecorderRef.current = mr;
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      mr.onstop = () => {
        const wasCancelled = cancelledRef.current;
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' });
        chunksRef.current = [];
        cleanupMedia();
        if (!wasCancelled && blob.size > 0) {
          void uploadBlob(blob);
        }
      };
      mr.start();
      setRecording(true);
      setElapsedS(0);
      timerRef.current = window.setInterval(() => {
        setElapsedS((s) => {
          const next = s + 1;
          if (next >= MAX_RECORDING_S) {
            mediaRecorderRef.current?.stop();
          }
          return next;
        });
      }, 1000);
    } catch (e) {
      cleanupMedia();
      setError(e instanceof Error ? e.message : 'Microphone permission denied or unavailable.');
    }
  };

  const handleStopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    } else {
      cleanupMedia();
    }
  };

  const handleCancel = async () => {
    cancelledRef.current = true;
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    cleanupMedia();
    setError(null);
    setNotice('Voice operation cancelled.');
    setTranscript('');
    setTranscribing(false);
    try {
      await interruptLucusVoice();
    } catch {
      // Ignore network error during local reset
    }
  };

  const handleSend = () => {
    const clean = transcript.trim();
    if (!clean) return;
    void onSendTranscript?.(clean);
    setTranscript('');
    setNotice('Transcript sent to conversation.');
  };

  return (
    <section className="rounded border p-3 space-y-2 text-xs" aria-label="Voice Conversation">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-sm">Local Voice Conversation (Qwen3-ASR)</h3>
        <div className="flex gap-2">
          <span className="px-1.5 py-0.5 rounded border">
            ASR: {asrReady ? 'Ready' : 'Unavailable'}
          </span>
          <span className="px-1.5 py-0.5 rounded border opacity-75">
            TTS: Unavailable (local only)
          </span>
        </div>
      </div>

      {error && <div role="alert" className="text-red-600">{error}</div>}
      {notice && <div className="text-green-700">{notice}</div>}

      <div className="flex flex-wrap gap-2 items-center">
        <select
          aria-label="Microphone device"
          value={selectedDevice}
          onChange={(e) => setSelectedDevice(e.target.value)}
          className="border rounded px-2 py-1"
        >
          {devices.length === 0 ? (
            <option value="">No input devices reported</option>
          ) : (
            devices.map((d) => (
              <option key={d.id} value={String(d.id)}>
                {d.name}
              </option>
            ))
          )}
        </select>

        <select
          aria-label="Speech language"
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          className="border rounded px-2 py-1"
        >
          <option value="auto">Auto</option>
          <option value="en">English</option>
          <option value="hi">Hindi</option>
          <option value="hinglish">Hinglish</option>
        </select>

        {!recording ? (
          <button
            type="button"
            disabled={transcribing}
            onClick={() => void handleStartRecording()}
            className="border rounded px-2 py-1 disabled:opacity-50"
          >
            Start Recording
          </button>
        ) : (
          <button
            type="button"
            onClick={handleStopRecording}
            className="border rounded px-2 py-1 text-red-600"
          >
            Stop ({elapsedS}s / {MAX_RECORDING_S}s)
          </button>
        )}

        <label className="border rounded px-2 py-1 cursor-pointer">
          {transcribing ? 'Transcribing...' : 'Upload Audio'}
          <input
            type="file"
            accept=".wav,.mp3,.flac,.ogg,audio/*"
            className="sr-only"
            disabled={transcribing || recording}
            onChange={(e) => void uploadBlob(e.target.files?.[0] as Blob)}
          />
        </label>

        <button type="button" onClick={() => void handleCancel()} className="border rounded px-2 py-1">
          Cancel
        </button>
      </div>

      <textarea
        aria-label="Editable transcript"
        placeholder="Recognized transcript appears here for review before sending..."
        value={transcript}
        onChange={(e) => setTranscript(e.target.value)}
        rows={2}
        className="w-full border rounded p-2"
      />

      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={handleSend}
          disabled={!transcript.trim()}
          className="border rounded px-3 py-1 disabled:opacity-50"
        >
          Send Transcript
        </button>
      </div>
    </section>
  );
}
