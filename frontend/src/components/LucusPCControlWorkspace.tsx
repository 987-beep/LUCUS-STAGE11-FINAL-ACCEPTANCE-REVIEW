import { useCallback, useEffect, useState } from 'react';
import {
  cancelLucusPcWorkflow,
  createLucusActionPlan,
  createLucusPcWorkflow,
  fetchLucusPcWorkflows,
  fetchLucusRunningApps,
  type LucusActionPlan,
  type LucusRunningWindow,
  type LucusWorkflow,
} from '../lib/lucus-api';

export function LucusPCControlWorkspace() {
  const [windows, setWindows] = useState<LucusRunningWindow[]>([]);
  const [selectedHwnd, setSelectedHwnd] = useState<number>(0);
  const [request, setRequest] = useState('');
  const [operation, setOperation] = useState('click');
  const [plan, setPlan] = useState<LucusActionPlan | null>(null);
  const [workflows, setWorkflows] = useState<LucusWorkflow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, wfs] = await Promise.all([
        fetchLucusRunningApps(),
        fetchLucusPcWorkflows(),
      ]);
      setWindows(list);
      setWorkflows(wfs);
      if (list.length > 0 && selectedHwnd === 0) {
        setSelectedHwnd(list[0].hwnd);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to discover running windows');
    } finally {
      setLoading(false);
    }
  }, [selectedHwnd]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handlePlan = async () => {
    if (!request.trim()) return;
    setError(null);
    try {
      const win = windows.find((w) => w.hwnd === selectedHwnd);
      const created = await createLucusActionPlan({
        request: request.trim(),
        target_app: win?.exe ?? 'unknown',
        target_hwnd: selectedHwnd,
        adapter_id: operation === 'send_text' ? 'win32_edit' : 'win32_button',
        operation,
      });
      setPlan(created);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Action plan failed');
    }
  };

  const handleQueueWorkflow = async () => {
    if (!plan) return;
    setError(null);
    try {
      await createLucusPcWorkflow(plan.request, [
        { adapter_id: plan.adapter_id, operation: plan.operation, hwnd: plan.target_hwnd },
      ]);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Workflow creation failed');
    }
  };

  const handleCancelWorkflow = async (wfId: string) => {
    setError(null);
    try {
      await cancelLucusPcWorkflow(wfId);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Workflow cancel failed');
    }
  };

  return (
    <section className="rounded border p-3 space-y-2 text-xs" aria-label="PC Control Workspace">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-semibold text-sm">PC Intelligence &amp; Action Planner</h3>
        <button type="button" onClick={() => void loadAll()} className="underline">
          {loading ? 'Refreshing...' : 'Refresh Windows'}
        </button>
      </div>

      {error && <div role="alert" className="text-red-600">{error}</div>}

      <div className="flex flex-wrap gap-2 items-center">
        <select
          aria-label="Target running window"
          value={String(selectedHwnd)}
          onChange={(e) => setSelectedHwnd(Number(e.target.value))}
          className="border rounded px-2 py-1 flex-1 min-w-[200px]"
        >
          {windows.length === 0 ? (
            <option value="0">No visible windows discovered</option>
          ) : (
            windows.map((w) => (
              <option key={w.hwnd} value={String(w.hwnd)}>
                {w.exe} — {w.title} (HWND {w.hwnd})
              </option>
            ))
          )}
        </select>

        <select
          aria-label="Planned operation"
          value={operation}
          onChange={(e) => setOperation(e.target.value)}
          className="border rounded px-2 py-1"
        >
          <option value="click">click (Level 1)</option>
          <option value="send_text">send_text (Level 2)</option>
        </select>
      </div>

      <div className="flex gap-2">
        <input
          type="text"
          placeholder="Describe intended PC action to plan..."
          value={request}
          onChange={(e) => setRequest(e.target.value)}
          className="border rounded px-2 py-1 flex-1"
        />
        <button type="button" onClick={() => void handlePlan()} className="border rounded px-3 py-1">
          Build Plan
        </button>
      </div>

      {plan && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">
            Plan {plan.plan_id} · Risk Level {plan.risk.level} ({plan.risk.label}) · {plan.status}
          </div>
          <div>Target: {plan.target_app} (HWND {plan.target_hwnd}) · Adapter: {plan.adapter_id}</div>
          <div className="opacity-80">{plan.verification_strategy}</div>
          <button type="button" onClick={() => void handleQueueWorkflow()} className="border rounded px-2 py-0.5">
            Queue Bounded Workflow
          </button>
        </div>
      )}

      {workflows.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Bounded Workflows ({workflows.length})</div>
          {workflows.slice(-5).map((wf) => (
            <div key={wf.workflowId} className="flex items-center justify-between gap-2">
              <span>
                {wf.workflowId} · {wf.name} · {wf.status} ({wf.steps[0]?.verificationStatus ?? 'PENDING'})
              </span>
              {wf.status === 'planned' && (
                <button type="button" onClick={() => void handleCancelWorkflow(wf.workflowId)} className="underline">
                  Cancel
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
