import { useState } from "react";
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
import { fetchLocalJson, type SummaryResponse } from "./api/client";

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

export default function App() {
  const [page, setPage] = useState<PageId>("overview");
  const [demoMode, setDemoMode] = useState<boolean>(false);
  const [token, setToken] = useState<string>("");
  const [liveSummary, setLiveSummary] = useState<SummaryResponse | null>(null);
  const [apiError, setApiError] = useState<string>("");

  const summary: SummaryResponse | null = demoMode ? SYNTHETIC_DEMO : liveSummary;
  const maxAppSeconds = summary?.top_apps[0]?.total_seconds || 1;

  async function handleConnectLocalApi() {
    setApiError("");
    try {
      const data = await fetchLocalJson<SummaryResponse>(
        { baseUrl: "http://127.0.0.1:8000", token },
        "/api/v1/summary"
      );
      setLiveSummary(data);
    } catch (err) {
      setApiError(err instanceof Error ? err.message : "Could not reach Local API");
    }
  }

  return (
    <div className="min-h-screen flex bg-[#F3EEE3] text-[#111111]">
      {/* Ink Black Sidebar */}
      <aside className="w-64 shrink-0 bg-[#111111] text-[#F3EEE3] p-5 flex flex-col">
        <div className="mb-7 flex items-center gap-2.5">
          <span className="h-3 w-3 rounded-full bg-[#D9541E]" />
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
              onClick={handleConnectLocalApi}
              className="w-full rounded-md bg-[#D9541E] hover:bg-[#B84314] text-[#F3EEE3] font-medium py-1.5 transition"
            >
              Connect 127.0.0.1:8000
            </button>
            {apiError && <p className="text-[11px] text-[#D9541E]">{apiError}</p>}
          </div>
        </div>
      </aside>

      {/* Cream Main Canvas */}
      <main className="flex-1 p-8 overflow-y-auto">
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
              : liveSummary
                ? "Connected: 127.0.0.1:8000"
                : "Offline / Waiting for Local API"}
          </span>
        </header>

        {page === "overview" && (
          <div className="space-y-6">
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
                    const pct = Math.max(6, Math.round((row.total_seconds / maxAppSeconds) * 100));
                    return (
                      <li key={row.app_name} className="space-y-1.5">
                        <div className="flex items-center justify-between text-sm">
                          <span className="font-mono font-medium text-[#111111]">{row.app_name}</span>
                          <span className="text-[#5A544B]">
                            {formatDuration(row.total_seconds)} · {row.event_count} events
                          </span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-[#E2DACB] overflow-hidden">
                          <div
                            className="h-full rounded-full bg-[#D9541E]"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-sm text-[#5A544B]">
                  Paste your local API token in the sidebar to load measured SQLite data, or toggle{" "}
                  <strong className="text-[#111111]">Demo Mode (Synthetic)</strong> to preview the layout.
                </p>
              )}
            </div>
          </div>
        )}

        {page === "ml" && (
          <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6">
            <h3 className="text-base font-semibold text-[#111111] mb-2">Data-Insufficient State</h3>
            <p className="text-sm text-[#5A544B]">
              FlowBack never fabricates predictions or model metrics. Random Forest and Isolation
              Forest models activate in Phase 8 once enough real historical activity records exist.
            </p>
          </div>
        )}

        {page !== "overview" && page !== "ml" && (
          <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6">
            <h3 className="text-base font-semibold text-[#111111] mb-2">
              {NAV_ITEMS.find((n) => n.id === page)?.label}
            </h3>
            <p className="text-sm text-[#5A544B]">
              Styled with the Cream (<code>#F3EEE3</code>), Ink Black (<code>#111111</code>), and
              Burnt Orange (<code>#D9541E</code>) palette. Real data populates as each phase is
              enabled.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
