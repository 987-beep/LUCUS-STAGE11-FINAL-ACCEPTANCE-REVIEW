import { useEffect, useState } from 'react';
import {
  analyzeLucusVisionUpload,
  cancelLucusVision,
  fetchLucusVisionMonitors,
  fetchLucusVisionStatus,
  type LucusMonitor,
  type LucusVisionStatus,
} from '../lib/lucus-api';

const STARTER_PROMPTS = [
  'Describe what is visible on my screen.',
  'Explain this application window.',
  'Summarize the visible content.',
  'Identify visible UI controls.',
  'Explain this error message.',
];

export function LucusVisionSection() {
  const [status, setStatus] = useState<LucusVisionStatus | null>(null);
  const [monitors, setMonitors] = useState<LucusMonitor[]>([]);
  const [selectedMonitor, setSelectedMonitor] = useState<string>('1');
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [prompt, setPrompt] = useState('Describe what is visible on my screen.');
  const [analyzing, setAnalyzing] = useState(false);
  const [response, setResponse] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const [st, mons] = await Promise.all([
          fetchLucusVisionStatus(),
          fetchLucusVisionMonitors(),
        ]);
        setStatus(st);
        setMonitors(mons.monitors ?? []);
        if (mons.monitors && mons.monitors.length > 0) {
          setSelectedMonitor(String(mons.monitors[0].index));
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : 'Unable to query vision status');
      }
    })();
  }, []);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handleFileChange = (file: File | null) => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setImageFile(file);
    setPreviewUrl(file ? URL.createObjectURL(file) : null);
    setResponse('');
    setError(null);
    setNotice(file ? 'Image loaded locally. Press Analyze to run local VLM.' : null);
  };

  const handleAnalyze = async () => {
    if (!imageFile || analyzing) return;
    setError(null);
    setNotice(null);
    setAnalyzing(true);
    try {
      const res = await analyzeLucusVisionUpload(imageFile, prompt);
      if (!res.ok) {
        setError(res.detail || 'Vision analysis failed.');
      } else {
        setResponse(res.response || '(Empty response)');
        setNotice(`Completed locally${res.elapsedMs ? ` in ${(res.elapsedMs / 1000).toFixed(1)}s` : ''}. Output is untrusted data.`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Vision request failed.');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleCancel = async () => {
    setAnalyzing(false);
    setNotice('Vision analysis cancelled.');
    try {
      await cancelLucusVision();
    } catch {
      // Ignore network errors during cancel reset
    }
  };

  return (
    <section className="rounded border p-3 space-y-2 text-xs" aria-label="Local Vision">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-sm">Local Vision &amp; Screen Understanding</h3>
        <div className="flex gap-2">
          <span className="px-1.5 py-0.5 rounded border">
            Local-only · {status?.selectedPair ?? 'minicpm_v_1b'}
          </span>
          <span className="px-1.5 py-0.5 rounded border">
            Status: {status?.ready ? 'Ready' : 'Unavailable'}
          </span>
        </div>
      </div>

      {error && <div role="alert" className="text-red-600">{error}</div>}
      {notice && <div className="text-green-700">{notice}</div>}

      <div className="flex flex-wrap gap-2 items-center">
        <select
          aria-label="Monitor selection"
          value={selectedMonitor}
          onChange={(e) => setSelectedMonitor(e.target.value)}
          className="border rounded px-2 py-1"
        >
          {monitors.length === 0 ? (
            <option value="1">No monitors reported</option>
          ) : (
            monitors.map((m) => (
              <option key={m.index} value={String(m.index)}>
                Display {m.index} ({m.width}×{m.height})
              </option>
            ))
          )}
        </select>

        <label className="border rounded px-2 py-1 cursor-pointer">
          Upload Image
          <input
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            disabled={analyzing}
            onChange={(e) => handleFileChange(e.target.files?.[0] ?? null)}
          />
        </label>

        {imageFile && (
          <button
            type="button"
            onClick={() => handleFileChange(null)}
            className="border rounded px-2 py-1"
          >
            Clear Image
          </button>
        )}
      </div>

      {previewUrl && (
        <img
          src={previewUrl}
          alt="Selected local preview"
          className="max-h-40 rounded border object-contain"
        />
      )}

      <div className="flex flex-wrap gap-1">
        {STARTER_PROMPTS.map((sp) => (
          <button
            key={sp}
            type="button"
            onClick={() => setPrompt(sp)}
            className="border rounded px-1.5 py-0.5 opacity-80 hover:opacity-100"
          >
            {sp}
          </button>
        ))}
      </div>

      <textarea
        aria-label="Vision question"
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        rows={2}
        className="w-full border rounded p-2"
      />

      <div className="flex justify-end gap-2">
        {analyzing && (
          <button type="button" onClick={() => void handleCancel()} className="border rounded px-2 py-1">
            Cancel
          </button>
        )}
        <button
          type="button"
          onClick={() => void handleAnalyze()}
          disabled={!imageFile || analyzing}
          className="border rounded px-3 py-1 disabled:opacity-50"
        >
          {analyzing ? 'Analyzing...' : 'Analyze Image'}
        </button>
      </div>

      {response && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium opacity-75">Untrusted Vision Output (read-only)</div>
          <pre className="whitespace-pre-wrap font-sans">{response}</pre>
        </div>
      )}
    </section>
  );
}
