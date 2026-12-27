import { type KeyboardEvent, type ReactNode, useCallback, useRef, useState } from 'react';
import { LucusCompanion } from './LucusCompanion';
import { LucusGlobalDashboard, type LucusWorkspaceTabId } from './LucusGlobalDashboard';
import { LucusGlobalEmergencyBar } from './LucusGlobalEmergencyBar';
import type { ModelLifecycleState } from '../lib/lucus-status';

export interface LucusWorkspaceTabItem {
  id: LucusWorkspaceTabId;
  label: string;
  description: string;
  content: ReactNode;
}

export interface LucusWorkspaceShellProps {
  tabs: LucusWorkspaceTabItem[];
  initialTab?: LucusWorkspaceTabId;
  activeTab?: LucusWorkspaceTabId;
  onTabChange?: (tab: LucusWorkspaceTabId) => void;
}

export function LucusWorkspaceShell({
  tabs,
  initialTab = 'dashboard',
  activeTab: controlledTab,
  onTabChange,
}: LucusWorkspaceShellProps) {
  const [internalTab, setInternalTab] = useState<LucusWorkspaceTabId>(initialTab);
  const activeTab = controlledTab ?? internalTab;
  const setActiveTab = useCallback(
    (next: LucusWorkspaceTabId) => {
      if (controlledTab === undefined) {
        setInternalTab(next);
      }
      onTabChange?.(next);
    },
    [controlledTab, onTabChange],
  );
  const [emergencyStopped, setEmergencyStopped] = useState<boolean>(false);
  const [lifecycleState, setLifecycleState] = useState<ModelLifecycleState | null>(null);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const handleTabKeyDown = useCallback(
    (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
      if (tabs.length === 0) return;
      let nextIndex: number | null = null;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
        nextIndex = (index + 1) % tabs.length;
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
        nextIndex = (index - 1 + tabs.length) % tabs.length;
      } else if (e.key === 'Home') {
        nextIndex = 0;
      } else if (e.key === 'End') {
        nextIndex = tabs.length - 1;
      }
      if (nextIndex !== null) {
        e.preventDefault();
        const nextId = tabs[nextIndex].id;
        setActiveTab(nextId);
        tabRefs.current[nextId]?.focus();
      }
    },
    [tabs, setActiveTab],
  );

  return (
    <section
      aria-label="LUCUS Controls"
      data-testid="lucus-workspace-shell"
      className="border-t border-border bg-background text-foreground"
    >
      <LucusGlobalEmergencyBar
        onEmergencyStopChange={setEmergencyStopped}
        onLifecycleStateChange={setLifecycleState}
      />

      <div className="flex flex-col md:flex-row min-h-[360px]">
        <nav
          aria-label="LUCUS Workspace Navigation"
          className="w-full md:w-56 shrink-0 border-b md:border-b-0 md:border-r border-border bg-card/40 p-2"
        >
          <div role="tablist" aria-orientation="vertical" className="flex md:flex-col gap-1 overflow-x-auto">
            {tabs.map((tab, idx) => {
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[tab.id] = el;
                  }}
                  id={`lucus-tab-${tab.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls={`lucus-panel-${tab.id}`}
                  tabIndex={selected ? 0 : -1}
                  data-testid={`workspace-nav-${tab.id}`}
                  onClick={() => setActiveTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`flex flex-col items-start rounded px-2.5 py-1.5 text-left text-xs transition-colors ${
                    selected
                      ? 'bg-accent text-accent-foreground font-semibold border border-border'
                      : 'hover:bg-accent/40 text-muted-foreground'
                  }`}
                >
                  <span>{tab.label}</span>
                  <span className="hidden md:inline text-[10px] opacity-75">{tab.description}</span>
                </button>
              );
            })}
          </div>
          {emergencyStopped && (
            <div className="mt-3 rounded border border-red-500/60 bg-red-500/10 p-2 text-[11px] text-red-600 dark:text-red-400">
              EmergencyStop is active across all tabs.
            </div>
          )}
          <LucusCompanion emergencyStopped={emergencyStopped} lifecycleState={lifecycleState} />
        </nav>

        <main className="flex-1 min-w-0 overflow-x-auto">
          {tabs.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <div
                key={tab.id}
                id={`lucus-panel-${tab.id}`}
                role="tabpanel"
                aria-labelledby={`lucus-tab-${tab.id}`}
                hidden={!isActive}
                aria-hidden={!isActive}
                data-testid={`workspace-tabpanel-${tab.id}`}
                className={isActive ? 'block' : 'hidden'}
              >
                {tab.content}
              </div>
            );
          })}
        </main>
      </div>
    </section>
  );
}

export { LucusGlobalDashboard };
