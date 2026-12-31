import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AppWindow,
  Bot,
  Brain,
  Clock,
  Cloud,
  ExternalLink,
  FolderKanban,
  History,
  LayoutDashboard,
  RotateCcw,
  Settings,
  ShieldAlert,
} from "lucide-react";
import {
  apiRequest,
  readTauriLocalToken,
  type AgentStatus,
  type AppUsageRow,
  type LocalApiClientConfig,
  type ProjectUsageRow,
  type SummaryResponse,
} from "./api/client";
import {
  AppIconBadge,
  AssistantView,
  categoryColor,
  inferCategory,
  MLView,
  openLocalResource,
  RecoveryView,
  SettingsView,
  SyncView,
  type DailyAnalysis,
  type LiveEventRow,
  type SessionRow,
  type TransitionRow,
} from "./components/SecondaryPages";

const APP_VERSION = "1.0.3";

function isNewerVersion(remoteTag: string, current: string): boolean {
  const clean = (v: string) =>
    v
      .trim()
      .replace(/^v/i, "")
      .split(".")
      .map((n) => parseInt(n, 10) || 0);
  const a = clean(remoteTag);
  const b = clean(current);
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const av = a[i] ?? 0;
    const bv = b[i] ?? 0;
    if (av > bv) return true;
    if (av < bv) return false;
  }
  return false;
}

type PageId =
  | "overview"
  | "live"
  | "apps"
  | "projects"
  | "sessions"
  | "recovery"
  | "ml"
  | "assistant"
  | "sync"
  | "settings";

const NAV_ITEMS: Array<{ id: PageId; label: string; icon: typeof Activity }> = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "live", label: "Live Activity", icon: Activity },
  { id: "apps", label: "Application Usage", icon: AppWindow },
  { id: "projects", label: "Project Analytics", icon: FolderKanban },
  { id: "sessions", label: "Session History", icon: History },
  { id: "recovery", label: "Workspace Recovery", icon: RotateCcw },
  { id: "ml", label: "ML Predictions", icon: Brain },
  { id: "assistant", label: "AI Assistant", icon: Bot },
  { id: "sync", label: "Devices & Sync", icon: Cloud },
  { id: "settings", label: "Settings & Privacy", icon: Settings },
];

const SYNTHETIC_DEMO: SummaryResponse = {
  is_synthetic: true,
  sessions: 4,
  activity_events: 128,
  app_transitions: 34,
  active_seconds: 14520,
  idle_seconds: 1680,
  top_apps: [
    { app_name: "Code.exe", event_count: 64, total_seconds: 7800 },
    { app_name: "chrome.exe", event_count: 32, total_seconds: 3900 },
    { app_name: "explorer.exe", event_count: 12, total_seconds: 720 },
  ],
};

function formatDuration(seconds: number): string {
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  return hrs > 0 ? `${hrs}h ${mins}m` : `${mins}m`;
}

export default function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [demoMode, setDemoMode] = useState(false);
  const [token, setToken] = useState("");
  const [connected, setConnected] = useState(false);
  const [agentStatus, setAgentStatus] = useState<AgentStatus | null>(null);
  const [liveSummary, setLiveSummary] = useState<SummaryResponse | null>(null);
  const [todayAnalysis, setTodayAnalysis] = useState<DailyAnalysis | null>(null);
  const [browserTabs, setBrowserTabs] = useState<Array<{ browser: string; title: string; url: string }>>([]);
  const [liveEvents, setLiveEvents] = useState<LiveEventRow[]>([]);
  const [appsUsage, setAppsUsage] = useState<AppUsageRow[]>([]);
  const [projectsUsage, setProjectsUsage] = useState<ProjectUsageRow[]>([]);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [transitions, setTransitions] = useState<TransitionRow[]>([]);
  const [apiError, setApiError] = useState("");
  const [updateInfo, setUpdateInfo] = useState<{ version: string; url: string } | null>(null);

  const cfg: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token };

  const loadAllForToken = useCallback(async (tok: string) => {
    if (!tok) return;
    const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token: tok };
    setApiError("");
    try {
      const [statusRes, sumRes, dailyRes, tabsRes] = await Promise.all([
        apiRequest<AgentStatus>(c, "/api/v1/agent/status"),
        apiRequest<SummaryResponse>(c, "/api/v1/summary"),
        apiRequest<DailyAnalysis>(c, "/api/v1/ml/daily-analysis").catch(() => null),
        apiRequest<{ tabs: Array<{ browser: string; title: string; url: string }> }>(c, "/api/v1/browser/tabs").catch(() => ({ tabs: [] })),
      ]);
      setAgentStatus(statusRes);
      setLiveSummary(sumRes);
      setTodayAnalysis(dailyRes);
      setBrowserTabs(tabsRes.tabs || []);
      setConnected(true);
    } catch (err) {
      setConnected(false);
      setApiError(err instanceof Error ? err.message : "Could not reach Local API");
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      for (let attempt = 0; attempt < 10 && active; attempt++) {
        const tauriToken = await readTauriLocalToken();
        if (tauriToken) {
          setToken(tauriToken);
          try {
            const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token: tauriToken };
            const [statusRes, sumRes, dailyRes, tabsRes] = await Promise.all([
              apiRequest<AgentStatus>(c, "/api/v1/agent/status"),
              apiRequest<SummaryResponse>(c, "/api/v1/summary"),
              apiRequest<DailyAnalysis>(c, "/api/v1/ml/daily-analysis").catch(() => null),
              apiRequest<{ tabs: Array<{ browser: string; title: string; url: string }> }>(c, "/api/v1/browser/tabs").catch(() => ({ tabs: [] })),
            ]);
            if (active) {
              setAgentStatus(statusRes);
              setLiveSummary(sumRes);
              setTodayAnalysis(dailyRes);
              setBrowserTabs(tabsRes.tabs || []);
              setConnected(true);
              setApiError("");
            }
            return;
          } catch {
            // Sidecar starting up
          }
        }
        await new Promise((r) => setTimeout(r, 1000));
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    fetch("https://api.github.com/repos/isrujalpatel/FlowBack/releases/latest")
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { tag_name?: string; html_url?: string; assets?: Array<{ name?: string; browser_download_url?: string }> } | null) => {
        if (!active || !data?.tag_name) return;
        if (isNewerVersion(data.tag_name, APP_VERSION)) {
          const exeAsset = data.assets?.find((a) => a.name === "FlowBackSetup.exe");
          setUpdateInfo({
            version: data.tag_name,
            url: exeAsset?.browser_download_url || data.html_url || "",
          });
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!connected || !token) return;
    const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token };
    if (page === "live") {
      Promise.all([
        apiRequest<{ events: LiveEventRow[] }>(c, "/api/v1/activity/live"),
        apiRequest<{ tabs: Array<{ browser: string; title: string; url: string }> }>(c, "/api/v1/browser/tabs").catch(() => ({ tabs: [] })),
      ])
        .then(([ev, tb]) => {
          setLiveEvents(ev.events);
          setBrowserTabs(tb.tabs || []);
        })
        .catch(() => {});
    } else if (page === "apps") {
      apiRequest<{ apps: AppUsageRow[] }>(c, "/api/v1/analytics/apps")
        .then((r) => setAppsUsage(r.apps))
        .catch(() => {});
    } else if (page === "projects") {
      apiRequest<{ projects: ProjectUsageRow[] }>(c, "/api/v1/analytics/projects")
        .then((r) => setProjectsUsage(r.projects))
        .catch(() => {});
    } else if (page === "sessions") {
      Promise.all([
        apiRequest<{ sessions: SessionRow[] }>(c, "/api/v1/sessions"),
        apiRequest<{ transitions: TransitionRow[] }>(c, "/api/v1/transitions"),
      ])
        .then(([s, t]) => {
          setSessions(s.sessions);
          setTransitions(t.transitions);
        })
        .catch(() => {});
    }
  }, [page, connected, token]);

  async function downloadCsv() {
    const res = await fetch(`${cfg.baseUrl}/api/v1/analytics/export.csv?granularity=daily`, {
      headers: { "X-FlowBack-Token": cfg.token },
    });
    const text = await res.text();
    const blob = new Blob([text], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "flowback-report.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  const summary: SummaryResponse | null = demoMode ? SYNTHETIC_DEMO : liveSummary;
  const timelineItems = todayAnalysis?.timeline || [];

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-[var(--bg)] text-[var(--text)]">
      {/* White Sidebar */}
      <aside className="w-full md:w-64 shrink-0 bg-[var(--surface)] border-b md:border-b-0 md:border-r border-[var(--border)] p-4 flex flex-col">
        <div className="mb-6 flex items-center gap-2.5">
          <img
            src="/flowback-logo.png"
            alt="FlowBack"
            className="h-9 w-9 rounded-lg border border-[var(--border)] bg-white"
          />
          <div>
            <h1 className="brand text-xl leading-none">FlowBack</h1>
            <p className="text-[11px] text-[var(--muted)] mt-0.5">Activity & Analytics</p>
          </div>
        </div>

        <nav className="space-y-1 flex-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = page === id;
            return (
              <button
                key={id}
                onClick={() => setPage(id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition ${
                  active
                    ? "bg-[var(--accent)] text-white"
                    : "text-[var(--text)] hover:bg-[var(--bg)]"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="mt-4 pt-4 border-t border-[var(--border)] space-y-2.5 text-xs">
          <label className="flex items-center justify-between cursor-pointer text-[var(--muted)]">
            <span>Demo Mode (Synthetic)</span>
            <input
              type="checkbox"
              checked={demoMode}
              onChange={(e) => setDemoMode(e.target.checked)}
              className="accent-[#4F46E5]"
            />
          </label>
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Local API Token"
            className="w-full rounded-lg border border-[var(--border)] bg-white px-2.5 py-1.5 text-xs"
          />
          <button
            onClick={() => loadAllForToken(token)}
            className="fb-btn-accent w-full py-1.5 text-xs"
          >
            {connected ? "Refresh Local API" : "Connect 127.0.0.1:8000"}
          </button>
          {apiError && <p className="text-[11px] text-red-600">{apiError}</p>}
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 p-6 md:p-8 overflow-y-auto">
        {updateInfo && (
          <div className="mb-5 fb-card border-[var(--accent)] p-4 flex flex-wrap items-center justify-between gap-3 text-sm">
            <span>
              <strong>Update Available ({updateInfo.version})</strong> — You are running v{APP_VERSION}.
            </span>
            <div className="flex items-center gap-2">
              {updateInfo.url && (
                <a href={updateInfo.url} target="_blank" rel="noreferrer" className="fb-btn-accent px-3 py-1.5 text-xs">
                  Download Update
                </a>
              )}
              <button onClick={() => setUpdateInfo(null)} className="fb-btn-outline px-2.5 py-1.5 text-xs">
                Dismiss
              </button>
            </div>
          </div>
        )}

        {connected && agentStatus && !agentStatus.consent_given && (
          <div className="mb-5 fb-card border-[var(--accent)] p-4 flex flex-wrap items-center justify-between gap-3 text-sm">
            <span className="text-[var(--muted)]">
              <strong className="text-[var(--text)]">Monitoring Consent Required:</strong>{" "}
              FlowBack records active apps, supported file paths, and non-incognito tabs locally (never keystrokes or passwords).
            </span>
            <button
              onClick={async () => {
                await apiRequest(cfg, "/api/v1/agent/consent", {
                  method: "POST",
                  body: JSON.stringify({ consent_given: true }),
                });
                await loadAllForToken(token);
              }}
              className="fb-btn-accent px-4 py-2 text-xs"
            >
              Enable Monitoring
            </button>
          </div>
        )}

        {demoMode && (
          <div className="mb-5 fb-card border-amber-400 bg-amber-50 p-3 text-xs text-amber-900 flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 shrink-0" />
            <strong>Synthetic Demo Mode:</strong> Preview data only, not measured from your PC.
          </div>
        )}

        <header className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-4">
          <h2 className="text-2xl font-bold text-[var(--text)]">
            {NAV_ITEMS.find((n) => n.id === page)?.label}
          </h2>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium text-[var(--muted)]">
            <Clock className="w-3.5 h-3.5 text-[var(--accent)]" />
            {demoMode ? "Synthetic Preview" : connected ? "Connected: 127.0.0.1:8000" : "Offline"}
          </span>
        </header>

        {/* OVERVIEW: 3 Summary Stats + Colored Day Timeline */}
        {page === "overview" && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="fb-card p-5">
                <p className="text-xs font-medium text-[var(--muted)]">Active Time</p>
                <p className="mt-1.5 text-3xl font-bold">
                  {summary ? formatDuration(summary.active_seconds) : "—"}
                </p>
              </div>
              <div className="fb-card p-5">
                <p className="text-xs font-medium text-[var(--muted)]">Apps Used</p>
                <p className="mt-1.5 text-3xl font-bold">
                  {todayAnalysis ? todayAnalysis.distinct_apps : summary ? summary.top_apps.length : "—"}
                </p>
              </div>
              <div className="fb-card p-5">
                <p className="text-xs font-medium text-[var(--muted)]">Websites / Tabs</p>
                <p className="mt-1.5 text-3xl font-bold">
                  {connected ? browserTabs.length + (todayAnalysis?.website_visits || 0) : "—"}
                </p>
              </div>
            </div>

            {/* Colored Day Timeline */}
            <div className="fb-card p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">Colored Day Timeline</h3>
                <div className="flex flex-wrap gap-3 text-xs text-[var(--muted)]">
                  {[
                    ["Browser", "#2563EB"],
                    ["Folder / Files", "#D97706"],
                    ["Code", "#7C3AED"],
                    ["Chat", "#0F9F7A"],
                    ["Other", "#8A8580"],
                  ].map(([label, color]) => (
                    <span key={label} className="inline-flex items-center gap-1.5">
                      <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: color }} />
                      {label}
                    </span>
                  ))}
                </div>
              </div>

              {timelineItems.length > 0 ? (
                <div className="flex w-full h-9 rounded-lg overflow-hidden border border-[var(--border)] bg-[var(--bg)]">
                  {timelineItems.map((seg, idx) => (
                    <div
                      key={idx}
                      style={{
                        flex: Math.max(1, seg.duration_seconds),
                        backgroundColor: categoryColor(inferCategory(seg.app_name, seg.category)),
                      }}
                      title={`${seg.app_name}: ${seg.title} (${formatDuration(seg.duration_seconds)})`}
                    />
                  ))}
                </div>
              ) : (
                <div className="flex w-full h-9 rounded-lg overflow-hidden border border-[var(--border)] bg-[var(--bg)] items-center justify-center text-xs text-[var(--muted)]">
                  {demoMode ? "Enable real monitoring to record your colored timeline." : "Waiting for today's activity events..."}
                </div>
              )}
            </div>

            {/* Open Browser Tabs Quick Restore */}
            {browserTabs.length > 0 && (
              <div className="fb-card p-5 space-y-2">
                <h3 className="text-sm font-semibold">Captured Open Tabs ({browserTabs.length})</h3>
                {browserTabs.slice(0, 8).map((tab, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-3 border-b border-[var(--border)] pb-2 last:border-0 text-sm">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <AppIconBadge appName={tab.browser} category="browser" />
                      <div className="min-w-0">
                        <p className="font-medium truncate">{tab.title || tab.url}</p>
                        <p className="text-xs text-[var(--muted)] truncate">{tab.url}</p>
                      </div>
                    </div>
                    <button
                      onClick={() => openLocalResource(cfg, "url", tab.url)}
                      className="fb-btn-outline shrink-0 inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Open
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* LIVE ACTIVITY with App Icons, Direct File Paths, and Browser Links */}
        {page === "live" && (
          <div className="space-y-4">
            <div className="fb-card p-5 space-y-3">
              <h3 className="text-sm font-semibold">Live Apps & Local Files</h3>
              {liveEvents.length === 0 ? (
                <p className="text-sm text-[var(--muted)]">No live activity recorded yet.</p>
              ) : (
                liveEvents.map((ev) => (
                  <div key={ev.id} className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-2.5 last:border-0 text-sm">
                    <div className="flex items-center gap-3 min-w-0">
                      <AppIconBadge appName={ev.app_name} />
                      <div className="min-w-0">
                        <p className="font-semibold">{ev.app_name}</p>
                        <p className="text-xs text-[var(--muted)] truncate">{ev.window_title || "(no title)"}</p>
                        {ev.project_path && (
                          <p className="text-xs font-mono text-[var(--accent)] truncate">{ev.project_path}</p>
                        )}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {ev.project_path && (
                        <button
                          onClick={() => openLocalResource(cfg, "path", ev.project_path!)}
                          className="fb-btn-outline inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                        >
                          <ExternalLink className="h-3.5 w-3.5" /> Open Path
                        </button>
                      )}
                      <span className="text-xs text-[var(--muted)]">
                        {new Date(ev.started_at).toLocaleTimeString()}
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>

            {browserTabs.length > 0 && (
              <div className="fb-card p-5 space-y-2">
                <h3 className="text-sm font-semibold">Open Browser Tabs (Direct Links)</h3>
                {browserTabs.map((tab, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-3 border-b border-[var(--border)] pb-2 last:border-0 text-sm">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <AppIconBadge appName={tab.browser} category="browser" />
                      <div className="min-w-0">
                        <p className="font-medium truncate">{tab.title || tab.url}</p>
                        <p className="text-xs text-[var(--muted)] truncate">{tab.url}</p>
                      </div>
                    </div>
                    <button
                      onClick={() => openLocalResource(cfg, "url", tab.url)}
                      className="fb-btn-outline shrink-0 inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Open in Browser
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {page === "apps" && (
          <div className="fb-card p-5 space-y-2.5">
            {appsUsage.length === 0 ? (
              <p className="text-sm text-[var(--muted)]">No measured application usage yet.</p>
            ) : (
              appsUsage.map((a) => (
                <div key={`${a.app_name}-${a.category}`} className="flex items-center justify-between border-b border-[var(--border)] pb-2.5 last:border-0 text-sm">
                  <div className="flex items-center gap-2.5">
                    <AppIconBadge appName={a.app_name} category={a.category} />
                    <span className="font-semibold">{a.app_name}</span>
                    <span className="text-xs text-[var(--muted)] capitalize">({a.category || "other"})</span>
                  </div>
                  <span className="text-[var(--muted)]">
                    {formatDuration((a.active_seconds || 0) + (a.idle_seconds || 0))} · {a.event_count} events
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {page === "projects" && (
          <div className="fb-card p-5 space-y-2.5">
            {projectsUsage.length === 0 ? (
              <p className="text-sm text-[var(--muted)]">No project/folder activity recorded yet.</p>
            ) : (
              projectsUsage.map((p) => (
                <div key={p.project_path} className="flex items-center justify-between gap-3 border-b border-[var(--border)] pb-2.5 last:border-0 text-sm">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <AppIconBadge appName="explorer.exe" category="folder" />
                    <span className="font-medium truncate">{p.project_path}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {p.project_path !== "Unassigned" && (
                      <button
                        onClick={() => openLocalResource(cfg, "path", p.project_path)}
                        className="fb-btn-outline inline-flex items-center gap-1 px-2 py-1 text-xs"
                      >
                        <ExternalLink className="h-3 w-3" /> Open
                      </button>
                    )}
                    <span className="text-xs text-[var(--muted)]">{formatDuration(p.active_seconds || 0)}</span>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {page === "sessions" && (
          <div className="space-y-4">
            <div className="flex justify-end">
              {connected && (
                <button onClick={downloadCsv} className="fb-btn-accent px-4 py-2 text-xs">
                  Export CSV Report
                </button>
              )}
            </div>
            <div className="fb-card p-5 space-y-2.5">
              <h3 className="font-semibold text-sm mb-2">Sessions ({sessions.length})</h3>
              {sessions.map((s) => (
                <div key={s.id} className="flex justify-between border-b border-[var(--border)] pb-2 text-sm last:border-0">
                  <span>{s.primary_project || "Unassigned"} · {new Date(s.started_at).toLocaleString()}</span>
                  <span className="text-[var(--muted)]">Active {formatDuration(s.active_seconds)}</span>
                </div>
              ))}
              {transitions.length > 0 && (
                <div className="pt-4">
                  <h4 className="font-semibold text-xs text-[var(--muted)] mb-2">Recent Transitions</h4>
                  {transitions.slice(0, 10).map((t) => (
                    <div key={t.id} className="text-xs font-mono text-[var(--muted)]">
                      {t.from_app} → {t.to_app}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {page === "recovery" && <RecoveryView cfg={cfg} connected={connected} />}
        {page === "ml" && <MLView cfg={cfg} connected={connected} />}
        {page === "assistant" && <AssistantView cfg={cfg} connected={connected} />}
        {page === "sync" && <SyncView cfg={cfg} connected={connected} />}
        {page === "settings" && (
          <SettingsView
            cfg={cfg}
            connected={connected}
            agentStatus={agentStatus}
            onReloadStatus={() => loadAllForToken(token)}
          />
        )}
      </main>
    </div>
  );
}
