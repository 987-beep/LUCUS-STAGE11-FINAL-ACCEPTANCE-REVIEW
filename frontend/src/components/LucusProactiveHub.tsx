import { useCallback, useEffect, useState } from 'react';
import {
  actOnLucusProactiveNotification,
  actOnLucusProactiveSuggestion,
  createLucusScheduledJob,
  fetchLucusProactiveHistory,
  fetchLucusProactiveNotifications,
  fetchLucusProactiveStatus,
  fetchLucusProactiveSuggestions,
  fetchLucusScheduledJobs,
  setLucusScheduledJobStatus,
  updateLucusProactiveConfig,
  type LucusProactiveHistoryItem,
  type LucusProactiveNotification,
  type LucusProactiveStatus,
  type LucusProactiveSuggestion,
  type LucusScheduledJob,
} from '../lib/lucus-api';

export function LucusProactiveHub() {
  const [status, setStatus] = useState<LucusProactiveStatus | null>(null);
  const [jobs, setJobs] = useState<LucusScheduledJob[]>([]);
  const [suggestions, setSuggestions] = useState<LucusProactiveSuggestion[]>([]);
  const [notifications, setNotifications] = useState<LucusProactiveNotification[]>([]);
  const [history, setHistory] = useState<LucusProactiveHistoryItem[]>([]);
  const [jobName, setJobName] = useState('');
  const [handler, setHandler] = useState('task_reminder');
  const [recurrence, setRecurrence] = useState('daily');
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [st, jlist, slist, nlist, hlist] = await Promise.all([
        fetchLucusProactiveStatus(),
        fetchLucusScheduledJobs(),
        fetchLucusProactiveSuggestions(),
        fetchLucusProactiveNotifications(),
        fetchLucusProactiveHistory(),
      ]);
      setStatus(st);
      setJobs(jlist);
      setSuggestions(slist);
      setNotifications(nlist);
      setHistory(hlist);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load Proactive Hub');
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleToggleEnabled = async () => {
    if (!status) return;
    setError(null);
    try {
      await updateLucusProactiveConfig({
        enabled: !status.config.enabled,
        profile: !status.config.enabled ? 'balanced' : 'disabled',
      });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update monitoring');
    }
  };

  const handleTogglePaused = async () => {
    if (!status) return;
    setError(null);
    try {
      await updateLucusProactiveConfig({ paused: !status.config.paused });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to toggle pause');
    }
  };

  const handleToggleConnectorChecks = async () => {
    if (!status) return;
    setError(null);
    try {
      await updateLucusProactiveConfig({
        allow_connector_checks: !status.config.allow_connector_checks,
      });
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update connector monitoring setting');
    }
  };

  const handleCreateJob = async () => {
    if (!jobName.trim()) return;
    setError(null);
    try {
      await createLucusScheduledJob({
        name: jobName.trim(),
        handler,
        recurrence,
        interval_s: recurrence === 'hourly' ? 3600 : 86400,
      });
      setJobName('');
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create scheduled job');
    }
  };

  const handleJobStatus = async (jobId: string, nextStatus: 'active' | 'paused' | 'cancelled') => {
    setError(null);
    try {
      await setLucusScheduledJobStatus(jobId, nextStatus);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update job status');
    }
  };

  const handleSuggestionAction = async (id: string, action: 'accept' | 'snooze' | 'dismiss') => {
    setError(null);
    try {
      await actOnLucusProactiveSuggestion(id, action);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update suggestion');
    }
  };

  const handleNotificationAction = async (id: string, action: 'read' | 'snooze' | 'dismiss') => {
    setError(null);
    try {
      await actOnLucusProactiveNotification(id, action);
      await loadAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to update notification');
    }
  };

  return (
    <section className="rounded border p-3 space-y-2 text-xs" aria-label="Proactive Intelligence Hub">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h3 className="font-semibold text-sm">Proactive Intelligence &amp; Scheduler</h3>
        <div className="flex gap-1.5">
          <button type="button" onClick={() => void handleToggleEnabled()} className="border rounded px-2 py-0.5">
            {status?.config.enabled ? 'Disable Monitoring' : 'Enable Monitoring'}
          </button>
          <button type="button" onClick={() => void handleTogglePaused()} disabled={!status?.config.enabled} className="border rounded px-2 py-0.5">
            {status?.config.paused ? 'Resume' : 'Pause'}
          </button>
          <button type="button" onClick={() => void handleToggleConnectorChecks()} className="border rounded px-2 py-0.5">
            Connector Checks: {status?.config.allow_connector_checks ? 'On' : 'Off'}
          </button>
        </div>
      </div>

      {status?.emergencyStopTriggered && (
        <div role="alert" className="rounded border border-red-500 p-1.5 text-red-600 font-medium">
          EmergencyStop Active — proactive jobs and event processing are halted.
        </div>
      )}

      {status?.lastResourcePauseReason && (
        <div className="rounded border border-amber-500 p-1.5 text-amber-700">
          Resource Pause: {status.lastResourcePauseReason}
        </div>
      )}

      <div className="grid grid-cols-4 gap-2">
        <div className="rounded border p-1.5">Profile: {status?.config.profile ?? 'disabled'}</div>
        <div className="rounded border p-1.5">Jobs: {status?.activeJobs ?? 0}</div>
        <div className="rounded border p-1.5">Suggestions: {status?.pendingSuggestions ?? 0}</div>
        <div className="rounded border p-1.5">Unread: {status?.unreadNotifications ?? 0}</div>
      </div>

      {error && <div role="alert" className="text-red-600">{error}</div>}

      <div className="flex flex-wrap gap-2 items-center">
        <input
          type="text"
          placeholder="New scheduled reminder or check..."
          value={jobName}
          onChange={(e) => setJobName(e.target.value)}
          className="border rounded px-2 py-1 flex-1 min-w-[160px]"
        />
        <select aria-label="Job handler" value={handler} onChange={(e) => setHandler(e.target.value)} className="border rounded px-2 py-1">
          <option value="task_reminder">task_reminder</option>
          <option value="project_review">project_review</option>
          <option value="connector_check">connector_check</option>
          <option value="resource_check">resource_check</option>
        </select>
        <select aria-label="Job recurrence" value={recurrence} onChange={(e) => setRecurrence(e.target.value)} className="border rounded px-2 py-1">
          <option value="once">once</option>
          <option value="hourly">hourly</option>
          <option value="daily">daily</option>
          <option value="weekly">weekly</option>
        </select>
        <button type="button" onClick={() => void handleCreateJob()} className="border rounded px-3 py-1">
          Add Schedule
        </button>
      </div>

      {jobs.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Scheduled Jobs ({jobs.length})</div>
          {jobs.slice(0, 5).map((j) => (
            <div key={j.job_id} className="flex items-center justify-between gap-2">
              <span>{j.name} · {j.handler} ({j.recurrence}) · {j.status}</span>
              <span className="flex gap-1">
                {j.status === 'active' && (
                  <button type="button" onClick={() => void handleJobStatus(j.job_id, 'paused')} className="border rounded px-1.5 py-0.5">Pause</button>
                )}
                {j.status === 'paused' && (
                  <button type="button" onClick={() => void handleJobStatus(j.job_id, 'active')} className="border rounded px-1.5 py-0.5">Resume</button>
                )}
                {j.status !== 'cancelled' && (
                  <button type="button" onClick={() => void handleJobStatus(j.job_id, 'cancelled')} className="border rounded px-1.5 py-0.5">Cancel</button>
                )}
              </span>
            </div>
          ))}
        </div>
      )}

      {suggestions.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Suggestions ({suggestions.length})</div>
          {suggestions.slice(0, 5).map((s) => (
            <div key={s.suggestion_id} className="flex items-center justify-between gap-2">
              <span>{s.title} ({s.source}) · {s.status}</span>
              {s.status === 'pending' && (
                <span className="flex gap-1">
                  <button type="button" onClick={() => void handleSuggestionAction(s.suggestion_id, 'accept')} className="border rounded px-1.5 py-0.5">Accept</button>
                  <button type="button" onClick={() => void handleSuggestionAction(s.suggestion_id, 'snooze')} className="border rounded px-1.5 py-0.5">Snooze</button>
                  <button type="button" onClick={() => void handleSuggestionAction(s.suggestion_id, 'dismiss')} className="border rounded px-1.5 py-0.5">Dismiss</button>
                </span>
              )}
            </div>
          ))}
        </div>
      )}

      {notifications.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Notifications ({notifications.length})</div>
          {notifications.slice(0, 5).map((n) => (
            <div key={n.notification_id} className="flex items-center justify-between gap-2">
              <span>[{n.priority}] {n.title}: {n.message} · {n.status}</span>
              <span className="flex gap-1">
                <button type="button" onClick={() => void handleNotificationAction(n.notification_id, 'read')} className="border rounded px-1.5 py-0.5">Read</button>
                <button type="button" onClick={() => void handleNotificationAction(n.notification_id, 'snooze')} className="border rounded px-1.5 py-0.5">Snooze</button>
                <button type="button" onClick={() => void handleNotificationAction(n.notification_id, 'dismiss')} className="border rounded px-1.5 py-0.5">Dismiss</button>
              </span>
            </div>
          ))}
        </div>
      )}

      {history.length > 0 && (
        <div className="rounded border p-2 space-y-1">
          <div className="font-medium">Activity History ({history.length})</div>
          {history.slice(0, 5).map((h) => (
            <div key={h.history_id}>
              {h.job_id} · {h.status} · {h.detail}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
