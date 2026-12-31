import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AppWindow,
  Bot,
  Brain,
  Clock,
  Cloud,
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
  AssistantView,
  MLView,
  RecoveryView,
  SettingsView,
  SyncView,
  type LiveEventRow,
  type SessionRow,
  type TransitionRow,
} from "./components/SecondaryPages";

const APP_VERSION = "1.0.2";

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
  notice: "SYNTHETIC DEMO DATA — Not measured from your computer.",
  sessions: 4,
  activity_events: 128,
  app_transitions: 34,
  active_seconds: 14520,
  idle_seconds: 1680,
  top_apps: [
    { app_name: "Code.exe", event_count: 64, total_seconds: 7800 },
    { app_name: "chrome.exe", event_count: 32, total_seconds: 3900 },
    { app_name: "windowsterminal.exe", event_count: 20, total_seconds: 2100 },
    { app_name: "explorer.exe", event_count: 12, total_seconds: 720 },
  ],
};

function formatDuration(seconds: number): string {
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  return hrs > 0 ? `${hrs}h ${mins}m` : `${mins}m`;
}

export interface InsightsResponse {
  status: string;
  dominant_category?: string | null;
  peak_active_hour?: number;
  top_categories: Array<{ category: string; hours: number; share_pct: number }>;
  usage_alerts: Array<{ severity: string; type: string; date: string; hours: number; message: string }>;
  where_you_left_off?: {
    last_app?: string;
    last_window_title?: string;
    last_project?: string | null;
    last_seen_at?: string;
    recent_tabs?: Array<{ title: string; url: string }>;
  };
}

export default function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [demoMode, setDemoMode] = useState<boolean>(false);
  const [token, setToken] = useState<string>("");
  const [connected, setConnected] = useState<boolean>(false);
  const [agentStatus, setAgentStatus] = useState<AgentStatus | null>(null);
  const [liveSummary, setLiveSummary] = useState<SummaryResponse | null>(null);
  const [insights, setInsights] = useState<InsightsResponse | null>(null);
  const [liveEvents, setLiveEvents] = useState<LiveEventRow[]>([]);
  const [appsUsage, setAppsUsage] = useState<AppUsageRow[]>([]);
  const [projectsUsage, setProjectsUsage] = useState<ProjectUsageRow[]>([]);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [transitions, setTransitions] = useState<TransitionRow[]>([]);
  const [apiError, setApiError] = useState<string>("");
  const [updateInfo, setUpdateInfo] = useState<{ version: string; url: string } | null>(null);

  const cfg: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token };

  const loadAllForToken = useCallback(async (tok: string) => {
    if (!tok) return;
    const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token: tok };
    setApiError("");
    try {
      const [statusRes, sumRes, insightsRes] = await Promise.all([
        apiRequest<AgentStatus>(c, "/api/v1/agent/status"),
        apiRequest<SummaryResponse>(c, "/api/v1/summary"),
        apiRequest<InsightsResponse>(c, "/api/v1/ml/insights").catch(() => null),
      ]);
      setAgentStatus(statusRes);
      setLiveSummary(sumRes);
      setInsights(insightsRes);
      setConnected(true);
    } catch (err) {
      setConnected(false);
      setApiError(err instanceof Error ? err.message : "Could not reach Local API");
    }
  }, []);

  // Auto-discover token via Tauri IPC when running inside desktop app (with startup retry while sidecar boots)
  useEffect(() => {
    let active = true;
    (async () => {
      for (let attempt = 0; attempt < 10 && active; attempt++) {
        const tauriToken = await readTauriLocalToken();
        if (tauriToken) {
          setToken(tauriToken);
          try {
            const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token: tauriToken };
            const [statusRes, sumRes, insightsRes] = await Promise.all([
              apiRequest<AgentStatus>(c, "/api/v1/agent/status"),
              apiRequest<SummaryResponse>(c, "/api/v1/summary"),
              apiRequest<InsightsResponse>(c, "/api/v1/ml/insights").catch(() => null),
            ]);
            if (active) {
              setAgentStatus(statusRes);
              setLiveSummary(sumRes);
              setInsights(insightsRes);
              setConnected(true);
              setApiError("");
            }
            return;
          } catch {
            // Sidecar may still be binding 127.0.0.1:8000; retry shortly
          }
        }
        await new Promise((r) => setTimeout(r, 1000));
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  // Silently check GitHub Releases on startup (fails quietly when offline)
  useEffect(() => {
    let active = true;
    fetch("https://api.github.com/repos/isrujalpatel/FlowBack/releases/latest")
      .then((res) => (res.ok ? res.json() : null))
      .then(
        (
          data: {
            tag_name?: string;
            html_url?: string;
            assets?: Array<{ name?: string; browser_download_url?: string }>;
          } | null
        ) => {
          if (!active || !data?.tag_name) return;
          if (isNewerVersion(data.tag_name, APP_VERSION)) {
            const exeAsset = data.assets?.find((a) => a.name === "FlowBackSetup.exe");
            setUpdateInfo({
              version: data.tag_name,
              url: exeAsset?.browser_download_url || data.html_url || "",
            });
          }
        }
      )
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  // Fetch page-specific data on navigation when connected
  useEffect(() => {
    if (!connected || !token) return;
    const c: LocalApiClientConfig = { baseUrl: "http://127.0.0.1:8000", token };
    if (page === "live") {
      apiRequest<{ events: LiveEventRow[] }>(c, "/api/v1/activity/live")
        .then((r) => setLiveEvents(r.events))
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

  async function grantConsentNow() {
    await apiRequest(cfg, "/api/v1/agent/consent", {
      method: "POST",
      body: JSON.stringify({ consent_given: true }),
    });
    await loadAllForToken(token);
  }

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
  const maxAppSeconds = summary?.top_apps[0]?.total_seconds || 1;

  return (
    <div className="min-h-screen flex bg-[#F3EEE3] text-[#111111]">
      {/* Ink Black Sidebar */}
      <aside className="w-64 shrink-0 bg-[#111111] text-[#F3EEE3] p-5 flex flex-col">
        <div className="mb-7 flex items-center gap-2.5">
          <svg width="28" height="28" viewBox="0 0 64 64" className="shrink-0" aria-hidden="true">
            <rect x="2" y="2" width="60" height="60" rx="14" fill="#111111" stroke="#D9541E" strokeWidth="3" />
            <path d="M44 20 A16 16 0 1 0 46 39" fill="none" stroke="#D9541E" strokeWidth="6" strokeLinecap="round" />
            <polygon points="39,14 50,15 46,26" fill="#F3EEE3" />
            <circle cx="32" cy="32" r="5.5" fill="#F3EEE3" />
          </svg>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-[#F3EEE3]">FlowBack</h1>
            <p className="text-[11px] text-[#F3EEE3]/60">Workspace Memory & Recovery</p>
          </div>
        </div>

        <nav className="space-y-1 flex-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = page === id;
            return (
              <button
                key={id}
                onClick={() => setPage(id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  active
                    ? "bg-[#D9541E] text-[#F3EEE3] shadow-sm"
                    : "text-[#F3EEE3]/75 hover:bg-white/10 hover:text-[#F3EEE3]"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="mt-4 pt-4 border-t border-white/15 space-y-3 text-xs">
          <label className="flex items-center justify-between cursor-pointer text-[#F3EEE3]/90">
            <span>Demo Mode (Synthetic)</span>
            <input
              type="checkbox"
              checked={demoMode}
              onChange={(e) => setDemoMode(e.target.checked)}
              className="accent-[#D9541E]"
            />
          </label>
          <div className="space-y-1.5">
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Local API Token"
              className="w-full rounded-md bg-white/10 border border-white/15 px-2.5 py-1.5 text-xs text-[#F3EEE3] placeholder:text-[#F3EEE3]/40 focus:outline-none focus:border-[#D9541E]"
            />
            <button
              onClick={() => loadAllForToken(token)}
              className="w-full rounded-md bg-[#D9541E] hover:bg-[#B84314] text-[#F3EEE3] font-medium py-1.5 transition"
            >
              {connected ? "Refresh 127.0.0.1:8000" : "Connect 127.0.0.1:8000"}
            </button>
            {apiError && <p className="text-[11px] text-[#D9541E]">{apiError}</p>}
          </div>
        </div>
      </aside>

      {/* Cream Main Canvas */}
      <main className="flex-1 p-8 overflow-y-auto">
        {updateInfo && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#D9541E] bg-[#111111] text-[#F3EEE3] px-4 py-3 text-sm">
            <span>
              <strong>New FlowBack Update Available ({updateInfo.version})</strong> — Running v{APP_VERSION}.
            </span>
            <div className="flex items-center gap-2">
              {updateInfo.url && (
                <a
                  href={updateInfo.url}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-lg bg-[#D9541E] px-3 py-1.5 text-xs font-semibold text-[#F3EEE3]"
                >
                  Download Update
                </a>
              )}
              <button
                onClick={() => setUpdateInfo(null)}
                className="rounded-lg border border-white/25 px-2.5 py-1.5 text-xs text-[#F3EEE3]/80"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        {connected && agentStatus && !agentStatus.consent_given && (
          <div className="mb-6 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-[#D9541E] bg-[#FAF7F1] p-4">
            <div className="text-sm">
              <strong className="text-[#111111]">Monitoring Consent Required:</strong>{" "}
              <span className="text-[#5A544B]">
                FlowBack tracks active windows, idle time, and supported workspace paths locally.
                It never captures keystrokes, passwords, private browsing, or screenshots.
              </span>
            </div>
            <button
              onClick={grantConsentNow}
              className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-xs font-semibold"
            >
              Enable Monitoring
            </button>
          </div>
        )}

        {demoMode && (
          <div className="mb-6 flex items-center gap-2 rounded-xl border border-[#D9541E]/40 bg-[#D9541E]/10 px-4 py-3 text-sm text-[#111111]">
            <ShieldAlert className="w-4 h-4 shrink-0 text-[#D9541E]" />
            <span>
              <strong>Synthetic Demo Mode:</strong> Values shown below are sample preview data,
              not measured activity from your device.
            </span>
          </div>
        )}

        <header className="mb-7 flex flex-wrap items-center justify-between gap-4 border-b border-[#E2DACB] pb-4">
          <div>
            <p className="text-xs uppercase tracking-widest text-[#D9541E] font-semibold">
              FlowBack Local-First
            </p>
            <h2 className="text-2xl font-bold text-[#111111]">
              {NAV_ITEMS.find((n) => n.id === page)?.label}
            </h2>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#111111]/15 bg-[#FAF7F1] px-3.5 py-1.5 text-xs font-medium text-[#111111]">
            <Clock className="w-3.5 h-3.5 text-[#D9541E]" />
            {demoMode
              ? "Synthetic Preview"
              : connected
                ? agentStatus?.paused
                  ? "Connected (Paused)"
                  : "Connected: 127.0.0.1:8000"
                : "Offline / Waiting for Local API"}
          </span>
        </header>

        {page === "overview" && (
          <div className="space-y-6">
            {insights?.usage_alerts && insights.usage_alerts.length > 0 && (
              <div className="rounded-2xl border border-[#D9541E] bg-[#D9541E]/10 p-4 space-y-1">
                <h3 className="text-sm font-bold text-[#111111]">Usage Balance Alert</h3>
                {insights.usage_alerts.map((al, idx) => (
                  <p key={idx} className="text-sm text-[#111111]">
                    • {al.message}
                  </p>
                ))}
              </div>
            )}

            {insights?.where_you_left_off?.last_app && (
              <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-[#111111]">Where You Left Off (Brief)</h3>
                  <span className="text-xs text-[#D9541E] font-medium">
                    Dominant: {insights.dominant_category || "—"}
                  </span>
                </div>
                <p className="text-sm text-[#5A544B]">
                  Last active in <strong className="text-[#111111]">{insights.where_you_left_off.last_app}</strong>
                  {insights.where_you_left_off.last_window_title
                    ? ` — ${insights.where_you_left_off.last_window_title}`
                    : ""}
                  {insights.where_you_left_off.last_project
                    ? ` (Project: ${insights.where_you_left_off.last_project})`
                    : ""}
                </p>
                {insights.where_you_left_off.recent_tabs &&
                  insights.where_you_left_off.recent_tabs.length > 0 && (
                    <p className="text-xs text-[#5A544B]">
                      Recent tabs:{" "}
                      {insights.where_you_left_off.recent_tabs.map((t) => t.title).join(" · ")}
                    </p>
                  )}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
              {[
                { label: "Active Time", value: summary ? formatDuration(summary.active_seconds) : "—" },
                { label: "Idle Time", value: summary ? formatDuration(summary.idle_seconds) : "—" },
                { label: "Sessions", value: summary ? String(summary.sessions) : "—" },
                { label: "Transitions", value: summary ? String(summary.app_transitions) : "—" },
              ].map((card, idx) => (
                <div
                  key={card.label}
                  className={`rounded-2xl p-5 border ${
                    idx === 0
                      ? "bg-[#111111] text-[#F3EEE3] border-[#111111]"
                      : "bg-[#FAF7F1] text-[#111111] border-[#E2DACB]"
                  }`}
                >
                  <p className={`text-xs font-medium ${idx === 0 ? "text-[#F3EEE3]/70" : "text-[#5A544B]"}`}>
                    {card.label}
                  </p>
                  <p className="mt-2 text-3xl font-bold tracking-tight">{card.value}</p>
                </div>
              ))}
            </div>

            <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-base font-semibold text-[#111111]">
                  Top Applications {summary?.is_synthetic ? "(Synthetic)" : "(Measured)"}
                </h3>
                <span className="text-xs font-medium text-[#D9541E]">
                  {summary ? `${summary.activity_events} events` : "No data"}
                </span>
              </div>
              {summary && summary.top_apps.length > 0 ? (
                <ul className="space-y-3">
                  {summary.top_apps.map((row) => {
                    const pct = Math.max(6, Math.round(((row.total_seconds || 0) / maxAppSeconds) * 100));
                    return (
                      <li key={row.app_name} className="space-y-1.5">
                        <div className="flex items-center justify-between text-sm">
                          <span className="font-mono font-medium text-[#111111]">{row.app_name}</span>
                          <span className="text-[#5A544B]">
                            {formatDuration(row.total_seconds || 0)} · {row.event_count} events
                          </span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-[#E2DACB] overflow-hidden">
                          <div className="h-full rounded-full bg-[#D9541E]" style={{ width: `${pct}%` }} />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-sm text-[#5A544B]">
                  Connect to <code>127.0.0.1:8000</code> or toggle{" "}
                  <strong className="text-[#111111]">Demo Mode (Synthetic)</strong> to preview.
                </p>
              )}
            </div>
          </div>
        )}

        {page === "live" && (
          <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-2">
            {liveEvents.length === 0 ? (
              <p className="text-sm text-[#5A544B]">No recorded live events yet.</p>
            ) : (
              liveEvents.map((ev) => (
                <div key={ev.id} className="flex flex-wrap justify-between border-b border-[#E2DACB] pb-2 text-sm last:border-0">
                  <div>
                    <span className="font-mono font-semibold mr-2">{ev.app_name}</span>
                    <span className="text-[#5A544B]">{ev.window_title || "(no title)"}</span>
                  </div>
                  <span className="text-xs text-[#5A544B]">
                    {ev.is_active ? "Active" : "Idle"} · {new Date(ev.started_at).toLocaleTimeString()}
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {page === "apps" && (
          <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-2">
            {appsUsage.length === 0 ? (
              <p className="text-sm text-[#5A544B]">No measured application usage yet.</p>
            ) : (
              appsUsage.map((a) => (
                <div key={`${a.app_name}-${a.category}`} className="flex justify-between border-b border-[#E2DACB] pb-2 text-sm last:border-0">
                  <span>
                    <strong className="font-mono">{a.app_name}</strong>{" "}
                    <span className="text-xs text-[#D9541E]">({a.category || "uncategorized"})</span>
                  </span>
                  <span className="text-[#5A544B]">
                    {formatDuration((a.active_seconds || 0) + (a.idle_seconds || 0))} · {a.event_count} events
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {page === "projects" && (
          <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-2">
            {projectsUsage.length === 0 ? (
              <p className="text-sm text-[#5A544B]">No project activity recorded yet.</p>
            ) : (
              projectsUsage.map((p) => (
                <div key={p.project_path} className="flex justify-between border-b border-[#E2DACB] pb-2 text-sm last:border-0">
                  <span className="font-medium">{p.project_path}</span>
                  <span className="text-[#5A544B]">
                    {formatDuration(p.active_seconds || 0)} · {p.event_count} events
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {page === "sessions" && (
          <div className="space-y-4">
            <div className="flex justify-end">
              {connected && (
                <button
                  onClick={downloadCsv}
                  className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-xs font-semibold"
                >
                  Export CSV Report
                </button>
              )}
            </div>
            <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-2">
              <h3 className="font-semibold text-sm mb-2">Sessions ({sessions.length})</h3>
              {sessions.map((s) => (
                <div key={s.id} className="flex justify-between border-b border-[#E2DACB] pb-2 text-sm last:border-0">
                  <span>{s.primary_project || "Unassigned"} · {new Date(s.started_at).toLocaleString()}</span>
                  <span className="text-[#5A544B]">Active {formatDuration(s.active_seconds)}</span>
                </div>
              ))}
              {transitions.length > 0 && (
                <div className="pt-4">
                  <h4 className="font-semibold text-xs text-[#5A544B] mb-2">Recent App Transitions</h4>
                  {transitions.slice(0, 10).map((t) => (
                    <div key={t.id} className="text-xs font-mono text-[#5A544B]">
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
