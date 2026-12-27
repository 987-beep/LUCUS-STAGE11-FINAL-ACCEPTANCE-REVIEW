import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  apiFetch: vi.fn(),
  init: vi.fn(),
  capture: vi.fn(),
  identify: vi.fn(),
  register: vi.fn(),
  opt_in_capturing: vi.fn(),
  opt_out_capturing: vi.fn(),
}));
vi.mock('./api', () => ({ apiFetch: mocks.apiFetch }));
vi.mock('posthog-js', () => ({
  default: {
    init: mocks.init,
    capture: mocks.capture,
    identify: mocks.identify,
    register: mocks.register,
    opt_in_capturing: mocks.opt_in_capturing,
    opt_out_capturing: mocks.opt_out_capturing,
  },
}));

const identity = (enabled: boolean) => ({
  enabled, key: enabled ? 'test-key' : '', anon_id: enabled ? 'test-id' : '',
  host: 'https://analytics.example.org', choice_recorded: true,
});
const response = (enabled: boolean) => ({
  ok: true, json: async () => identity(enabled),
});

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  let sdkInitialized = false;
  mocks.init.mockImplementation((_key, config) => {
    // Match PostHog: later init() calls do not call loaded again.
    if (sdkInitialized) return;
    sdkInitialized = true;
    config.loaded(mocks);
  });
});

describe('analytics sharing choice', () => {
  it('does not initialize or send when the backend reports sharing off', async () => {
    mocks.apiFetch.mockResolvedValue(response(false));
    const analytics = await import('./analytics');
    await analytics.initAnalytics();
    analytics.track('app_opened');
    expect(mocks.init).not.toHaveBeenCalled();
    expect(mocks.capture).not.toHaveBeenCalled();
  });

  it('keeps telemetry disabled even when saveAnalyticsPreference(true) is called', async () => {
    mocks.apiFetch.mockResolvedValue(response(true));
    const analytics = await import('./analytics');
    await analytics.saveAnalyticsPreference(true);
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    expect(mocks.init).not.toHaveBeenCalled();
    expect(mocks.opt_in_capturing).not.toHaveBeenCalled();
    analytics.track('app_opened');
    expect(mocks.capture).not.toHaveBeenCalled();
  });

  it('remains disabled after initAnalytics and saveAnalyticsPreference toggles', async () => {
    mocks.apiFetch.mockResolvedValue(response(false));
    const analytics = await import('./analytics');
    await analytics.initAnalytics();
    await analytics.saveAnalyticsPreference(true);
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    await analytics.saveAnalyticsPreference(false);
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    expect(analytics.getAnonId()).toBe('');
    analytics.track('app_opened');
    expect(mocks.capture).not.toHaveBeenCalled();
    expect(mocks.opt_out_capturing).toHaveBeenCalled();
  });

  it('never initializes or captures on repeated opt-in attempts', async () => {
    mocks.apiFetch.mockResolvedValue(response(true));
    const analytics = await import('./analytics');
    await analytics.saveAnalyticsPreference(true);
    await analytics.saveAnalyticsPreference(false);
    await analytics.saveAnalyticsPreference(true);

    expect(mocks.init).not.toHaveBeenCalled();
    expect(mocks.opt_in_capturing).not.toHaveBeenCalled();
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    expect(analytics.getAnonId()).toBe('');
    analytics.track('app_opened');
    expect(mocks.capture).not.toHaveBeenCalled();
  });

  it('never loads SDK or resumes capture on delayed calls', async () => {
    mocks.apiFetch.mockResolvedValue(response(true));
    const analytics = await import('./analytics');
    await analytics.initAnalytics();
    await analytics.saveAnalyticsPreference(false);
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    expect(mocks.init).not.toHaveBeenCalled();
    expect(mocks.opt_in_capturing).not.toHaveBeenCalled();
  });

  it('does not enable capture when saving the choice fails', async () => {
    mocks.apiFetch.mockResolvedValue({ ok: false });
    const analytics = await import('./analytics');
    await analytics.saveAnalyticsPreference(true);
    expect(mocks.init).not.toHaveBeenCalled();
    expect(analytics.isAnalyticsEnabled()).toBe(false);
  });

  it('stops browser capture while a decline is still being saved', async () => {
    mocks.apiFetch.mockResolvedValue(response(true));
    const analytics = await import('./analytics');
    await analytics.initAnalytics();
    let finishSave: (value: ReturnType<typeof response>) => void = () => {};
    mocks.apiFetch.mockImplementationOnce(() => new Promise((resolve) => { finishSave = resolve; }));
    const saving = analytics.saveAnalyticsPreference(false);
    analytics.track('app_opened');
    expect(analytics.isAnalyticsEnabled()).toBe(false);
    expect(mocks.capture).not.toHaveBeenCalled();
    finishSave(response(false));
    await saving;
  });

  it('ignores a stale startup response after an explicit decline', async () => {
    let finishStartup: (value: ReturnType<typeof response>) => void = () => {};
    mocks.apiFetch.mockImplementationOnce(() => new Promise((resolve) => { finishStartup = resolve; }));
    const analytics = await import('./analytics');
    const startup = analytics.initAnalytics();
    mocks.apiFetch.mockResolvedValue(response(false));
    await analytics.saveAnalyticsPreference(false);
    finishStartup(response(true));
    await startup;
    expect(mocks.init).not.toHaveBeenCalled();
    expect(analytics.isAnalyticsEnabled()).toBe(false);
  });
});
