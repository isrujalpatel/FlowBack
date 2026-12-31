import { useCallback, useEffect, useState } from "react";
import {
  Code2,
  ExternalLink,
  Folder,
  Gamepad2,
  Globe,
  MessageSquare,
  Monitor,
} from "lucide-react";
import { apiRequest, type AgentStatus, type LocalApiClientConfig } from "../api/client";

export interface LiveEventRow {
  id: string;
  app_name: string;
  window_title: string;
  project_path: string | null;
  started_at: string;
  duration_seconds: number;
  idle_seconds: number;
  is_active: number;
  is_redacted: number;
}

export interface SessionRow {
  id: string;
  started_at: string;
  ended_at: string | null;
  active_seconds: number;
  idle_seconds: number;
  primary_project: string | null;
}

export interface TransitionRow {
  id: number;
  from_app: string;
  to_app: string;
  transitioned_at: string;
}

export interface SnapshotRow {
  id: string;
  trigger_type: string;
  label: string | null;
  captured_at: string;
}

export interface PreviewResponse {
  snapshot_id: string;
  requires_confirmation: boolean;
  items: Array<{
    index: number;
    resource_type: string;
    label: string;
    target: string;
    restorable: boolean;
    reason: string;
  }>;
  unrestorable_notes: string[];
}

export interface DailyAnalysis {
  date: string;
  is_today_till_now: boolean;
  total_seconds: number;
  active_seconds: number;
  idle_seconds: number;
  distinct_apps: number;
  website_visits: number;
  categories: Array<{ category: string; seconds: number; hours: number; pct: number }>;
  top_apps: Array<{ app_name: string; category: string; total_seconds: number; hours: number; opens: number }>;
  hourly_seconds: number[];
  timeline: Array<{
    app_name: string;
    category: string;
    title: string;
    path: string | null;
    started_at: string;
    duration_seconds: number;
  }>;
  recent_websites: Array<{ domain: string; title: string; url: string; visited_at: string }>;
  suggestions: Array<{ severity: string; message: string }>;
}

export function inferCategory(appName: string, explicitCategory?: string): string {
  const c = (explicitCategory || "").toLowerCase();
  if (c && c !== "uncategorized" && c !== "other") return c;
  const a = (appName || "").toLowerCase();
  if (/chrome|msedge|edge|firefox|safari|brave/.test(a)) return "browser";
  if (/explorer|finder|word|winword|excel|powerpnt|acrobat|pdf|notepad/.test(a)) return "folder";
  if (/code|pycharm|terminal|powershell|cmd\.exe|cursor/.test(a)) return "code";
  if (/slack|teams|discord|whatsapp|telegram/.test(a)) return "chat";
  if (/steam|valorant|minecraft|roblox|epicgames|cs2/.test(a)) return "gaming";
  return "other";
}

export function categoryColor(cat: string): string {
  switch (cat.toLowerCase()) {
    case "browser":
    case "development_browser":
      return "#2563EB";
    case "folder":
    case "files":
      return "#D97706";
    case "code":
    case "development":
      return "#7C3AED";
    case "chat":
    case "communication":
      return "#0F9F7A";
    case "gaming":
      return "#DC2626";
    default:
      return "#8A8580";
  }
}

export function AppIconBadge({ appName, category }: { appName: string; category?: string }) {
  const cat = inferCategory(appName, category);
  const bg = categoryColor(cat);
  let Icon = Monitor;
  if (cat === "browser") Icon = Globe;
  else if (cat === "folder" || cat === "files") Icon = Folder;
  else if (cat === "code" || cat === "development") Icon = Code2;
  else if (cat === "chat" || cat === "communication") Icon = MessageSquare;
  else if (cat === "gaming") Icon = Gamepad2;
  return (
    <span
      className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-white"
      style={{ backgroundColor: bg }}
      title={`${appName} (${cat})`}
    >
      <Icon className="h-4 w-4" />
    </span>
  );
}

export async function openLocalResource(
  cfg: LocalApiClientConfig,
  resource_type: "url" | "path",
  target: string
): Promise<void> {
  await apiRequest(cfg, "/api/v1/open-resource", {
    method: "POST",
    body: JSON.stringify({ resource_type, target }),
  });
}

function fmtHoursMin(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${Math.round(seconds)}s`;
}

export function PieDonutChart({
  data,
}: {
  data: Array<{ category: string; pct: number; hours: number }>;
}) {
  const radius = 56;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  if (!data.length) {
    return (
      <div className="flex h-40 items-center justify-center text-xs text-[var(--muted)]">
        No data for this day yet.
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-6">
      <svg width="150" height="150" viewBox="0 0 150 150" className="shrink-0">
        {data.map((slice) => {
          const dash = (slice.pct / 100) * circumference;
          const el = (
            <circle
              key={slice.category}
              cx="75"
              cy="75"
              r={radius}
              fill="transparent"
              stroke={categoryColor(slice.category)}
              strokeWidth="22"
              strokeDasharray={`${dash} ${circumference}`}
              strokeDashoffset={-offset}
              transform="rotate(-90 75 75)"
            />
          );
          offset += dash;
          return el;
        })}
        <circle cx="75" cy="75" r="38" fill="#FFFFFF" />
      </svg>
      <ul className="space-y-1.5 text-sm">
        {data.map((slice) => (
          <li key={slice.category} className="flex items-center gap-2">
            <span
              className="inline-block h-3 w-3 rounded-sm"
              style={{ backgroundColor: categoryColor(slice.category) }}
            />
            <span className="capitalize font-medium">{slice.category}</span>
            <span className="text-xs text-[var(--muted)]">
              {slice.pct}% ({slice.hours}h)
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function MLView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const todayStr = new Date().toISOString().slice(0, 10);
  const [selectedDate, setSelectedDate] = useState(todayStr);
  const [analysis, setAnalysis] = useState<DailyAnalysis | null>(null);
  const [error, setError] = useState("");

  const loadAnalysis = useCallback(
    async (dateStr: string) => {
      if (!connected) return;
      setError("");
      try {
        const res = await apiRequest<DailyAnalysis>(
          cfg,
          `/api/v1/ml/daily-analysis?date=${encodeURIComponent(dateStr)}`
        );
        setAnalysis(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load daily analysis");
      }
    },
    [cfg, connected]
  );

  useEffect(() => {
    loadAnalysis(selectedDate);
  }, [selectedDate, loadAnalysis]);

  if (!connected) {
    return (
      <div className="fb-card p-6 text-sm text-[var(--muted)]">
        Connect to FlowBack (`127.0.0.1:8000`) to view automatic daily charts, analysis, and usage suggestions.
      </div>
    );
  }

  const maxAppSec = analysis?.top_apps[0]?.total_seconds || 1;
  const maxHourSec = Math.max(1, ...(analysis?.hourly_seconds || [1]));

  return (
    <div className="space-y-5">
      <div className="fb-card p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold">
            Daily Activity Analysis {analysis?.is_today_till_now ? "(Today — Till Now)" : ""}
          </h3>
          <p className="text-xs text-[var(--muted)]">
            Automatic charts and suggestions based on your recorded history — no manual training required.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="date"
            value={selectedDate}
            onChange={(e) => setSelectedDate(e.target.value)}
            className="rounded-lg border border-[var(--border)] bg-white px-3 py-1.5 text-sm"
          />
          <button onClick={() => setSelectedDate(todayStr)} className="fb-btn-outline px-3 py-1.5 text-xs">
            Today
          </button>
        </div>
      </div>

      {error && <p className="text-xs text-red-600">{error}</p>}

      {analysis && (
        <>
          {analysis.suggestions.length > 0 && (
            <div className="space-y-2">
              {analysis.suggestions.map((s, idx) => (
                <div
                  key={idx}
                  className={`fb-card p-4 text-sm font-medium ${
                    s.severity === "high"
                      ? "border-red-500 bg-red-50 text-red-900"
                      : s.severity === "warning"
                        ? "border-amber-500 bg-amber-50 text-amber-900"
                        : "border-emerald-500 bg-emerald-50 text-emerald-900"
                  }`}
                >
                  {s.message}
                </div>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="fb-card p-4">
              <p className="text-xs text-[var(--muted)]">Active Time</p>
              <p className="mt-1 text-2xl font-bold">{fmtHoursMin(analysis.active_seconds)}</p>
            </div>
            <div className="fb-card p-4">
              <p className="text-xs text-[var(--muted)]">Apps Used</p>
              <p className="mt-1 text-2xl font-bold">{analysis.distinct_apps}</p>
            </div>
            <div className="fb-card p-4">
              <p className="text-xs text-[var(--muted)]">Websites Visited</p>
              <p className="mt-1 text-2xl font-bold">{analysis.website_visits}</p>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="fb-card p-5">
              <h4 className="text-sm font-semibold mb-3">Category Share (Pie Chart)</h4>
              <PieDonutChart data={analysis.categories} />
            </div>

            <div className="fb-card p-5">
              <h4 className="text-sm font-semibold mb-3">App Usage Breakdown</h4>
              {analysis.top_apps.length === 0 ? (
                <p className="text-xs text-[var(--muted)]">No app usage recorded on {analysis.date}.</p>
              ) : (
                <ul className="space-y-3">
                  {analysis.top_apps.slice(0, 6).map((app) => (
                    <li key={app.app_name} className="space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <span className="flex items-center gap-2 font-medium">
                          <AppIconBadge appName={app.app_name} category={app.category} />
                          {app.app_name}
                        </span>
                        <span className="text-[var(--muted)]">
                          {fmtHoursMin(app.total_seconds)} · {app.opens}x
                        </span>
                      </div>
                      <div className="h-2 w-full rounded-full bg-[var(--bg)] overflow-hidden">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${Math.max(4, Math.round((app.total_seconds / maxAppSec) * 100))}%`,
                            backgroundColor: categoryColor(app.category),
                          }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <div className="fb-card p-5">
            <h4 className="text-sm font-semibold mb-3">Hourly Activity Chart</h4>
            <div className="flex items-end gap-1 h-28">
              {analysis.hourly_seconds.map((sec, hr) => {
                const hPct = Math.round((sec / maxHourSec) * 100);
                return (
                  <div key={hr} className="flex-1 flex flex-col items-center gap-1" title={`${hr}:00 — ${fmtHoursMin(sec)}`}>
                    <div className="w-full flex items-end h-20">
                      <div
                        className="w-full rounded-t"
                        style={{
                          height: `${sec > 0 ? Math.max(8, hPct) : 2}%`,
                          backgroundColor: sec > 0 ? "#4F46E5" : "#EADFCB",
                        }}
                      />
                    </div>
                    <span className="text-[10px] text-[var(--muted)]">{hr % 4 === 0 ? hr : ""}</span>
                  </div>
                );
              })}
            </div>
          </div>

          {analysis.recent_websites.length > 0 && (
            <div className="fb-card p-5">
              <h4 className="text-sm font-semibold mb-3">Websites Opened on {analysis.date}</h4>
              <ul className="space-y-2 text-sm">
                {analysis.recent_websites.map((site, idx) => (
                  <li key={idx} className="flex items-center justify-between gap-3 border-b border-[var(--border)] pb-2 last:border-0">
                    <div className="min-w-0">
                      <p className="font-medium truncate">{site.title || site.domain}</p>
                      <p className="text-xs text-[var(--muted)] truncate">{site.url}</p>
                    </div>
                    <button
                      onClick={() => openLocalResource(cfg, "url", site.url)}
                      className="fb-btn-outline shrink-0 inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Open
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export function RecoveryView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const [snapshots, setSnapshots] = useState<SnapshotRow[]>([]);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [report, setReport] = useState<Record<string, unknown> | null>(null);
  const [label, setLabel] = useState("");
  const [msg, setMsg] = useState("");

  async function loadSnapshots() {
    if (!connected) return;
    const res = await apiRequest<{ snapshots: SnapshotRow[] }>(cfg, "/api/v1/snapshots");
    setSnapshots(res.snapshots);
  }

  async function createSnapshot() {
    setMsg("");
    await apiRequest(cfg, "/api/v1/snapshots", {
      method: "POST",
      body: JSON.stringify({ trigger_type: "manual", label: label || "Manual Snapshot" }),
    });
    setLabel("");
    await loadSnapshots();
    setMsg("Snapshot captured.");
  }

  async function loadPreview(id: string) {
    setReport(null);
    const prev = await apiRequest<PreviewResponse>(cfg, `/api/v1/snapshots/${id}/preview`);
    setPreview(prev);
    setSelected(prev.items.filter((i) => i.restorable).map((i) => i.index));
  }

  async function confirmRestore() {
    if (!preview) return;
    const res = await apiRequest<Record<string, unknown>>(
      cfg,
      `/api/v1/snapshots/${preview.snapshot_id}/restore`,
      {
        method: "POST",
        body: JSON.stringify({ confirmed: true, selected_indices: selected }),
      }
    );
    setReport(res);
  }

  if (!connected) {
    return (
      <div className="fb-card p-6 text-sm text-[var(--muted)]">
        Connect to FlowBack (`127.0.0.1:8000`) to capture and restore workspace snapshots.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="fb-card p-4 flex flex-wrap gap-3 items-center">
        <input
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="Snapshot label (optional)"
          className="rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm flex-1 min-w-[200px]"
        />
        <button onClick={createSnapshot} className="fb-btn-accent px-4 py-2 text-sm">
          Capture Snapshot
        </button>
        <button onClick={loadSnapshots} className="fb-btn-outline px-4 py-2 text-sm">
          Refresh List
        </button>
        {msg && <span className="text-xs text-[var(--accent)] font-medium">{msg}</span>}
      </div>

      <div className="fb-card p-5 space-y-3">
        <h3 className="font-semibold text-sm">Saved Snapshots ({snapshots.length})</h3>
        {snapshots.map((s) => (
          <div key={s.id} className="flex items-center justify-between border-b border-[var(--border)] pb-2 last:border-0 text-sm">
            <div>
              <span className="font-medium">{s.label || s.trigger_type}</span>
              <span className="ml-2 text-xs text-[var(--muted)]">{new Date(s.captured_at).toLocaleString()}</span>
            </div>
            <button onClick={() => loadPreview(s.id)} className="fb-btn-outline px-3 py-1 text-xs">
              Preview Restore
            </button>
          </div>
        ))}
      </div>

      {preview && (
        <div className="fb-card p-5 border-[var(--accent)] space-y-4">
          <h3 className="font-semibold">Restore Preview (Confirmation Required)</h3>
          <div className="space-y-2">
            {preview.items.map((item) => (
              <label key={item.index} className="flex items-start gap-2.5 text-sm">
                <input
                  type="checkbox"
                  disabled={!item.restorable}
                  checked={selected.includes(item.index)}
                  onChange={(e) =>
                    setSelected((prev) =>
                      e.target.checked ? [...prev, item.index] : prev.filter((x) => x !== item.index)
                    )
                  }
                  className="mt-1 accent-[#4F46E5]"
                />
                <div>
                  <span className="font-mono text-xs px-1.5 py-0.5 rounded bg-[var(--bg)] border border-[var(--border)] mr-2">
                    {item.resource_type}
                  </span>
                  <span className="font-medium">{item.label}</span>
                  <p className="text-xs text-[var(--muted)]">{item.reason}</p>
                </div>
              </label>
            ))}
          </div>
          <div className="rounded-lg bg-[var(--bg)] border border-[var(--border)] p-3 text-xs text-[var(--muted)] space-y-1">
            {preview.unrestorable_notes.map((n, i) => (
              <p key={i}>• {n}</p>
            ))}
          </div>
          <button onClick={confirmRestore} className="fb-btn-accent px-4 py-2 text-sm">
            Confirm & Restore Selected
          </button>
        </div>
      )}

      {report && (
        <pre className="fb-card p-4 text-xs overflow-x-auto bg-[var(--bg)]">
          {JSON.stringify(report, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function AssistantView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const [query, setQuery] = useState("");
  const [useOllama, setUseOllama] = useState(false);
  const [resp, setResp] = useState<{
    mode?: string;
    engine?: string;
    status?: string;
    answer?: string;
    details?: Array<{
      type: string;
      app_name?: string;
      label: string;
      url?: string;
      path?: string | null;
      timestamp?: string;
      duration_seconds?: number;
    }>;
    sources?: Array<{ session_id?: string; started_at?: string; primary_project?: string; snippet?: string }>;
  } | null>(null);

  async function ask() {
    if (!query.trim()) return;
    const defaultCloudUrl =
      (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_CLOUD_API_URL || "";
    setResp(
      await apiRequest(cfg, "/api/v1/assistant/ask", {
        method: "POST",
        body: JSON.stringify({
          query,
          use_ollama: useOllama,
          ...(defaultCloudUrl ? { cloud_api_url: defaultCloudUrl } : {}),
        }),
      })
    );
  }

  async function reindex() {
    await apiRequest(cfg, "/api/v1/assistant/index", { method: "POST" });
    setResp({ status: "ok", mode: "index", answer: "Session history re-indexed locally." });
  }

  if (!connected) {
    return (
      <div className="fb-card p-6 text-sm text-[var(--muted)]">
        Connect to FlowBack (`127.0.0.1:8000`) to ask about any date, app, or website (no API key needed).
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="fb-card p-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. 'On 30 December 2025 how many times I opened Google Chrome?'"
            className="flex-1 min-w-[260px] rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm"
          />
          <button onClick={ask} className="fb-btn-accent px-4 py-2 text-sm">
            Ask
          </button>
          <button onClick={reindex} className="fb-btn-outline px-4 py-2 text-sm">
            Re-index
          </button>
        </div>
        <label className="inline-flex items-center gap-2 text-xs text-[var(--muted)]">
          <input type="checkbox" checked={useOllama} onChange={(e) => setUseOllama(e.target.checked)} className="accent-[#4F46E5]" />
          Optional local Ollama (`127.0.0.1:11434`)
        </label>
      </div>

      {resp && (
        <div className="fb-card p-5 space-y-4 text-sm">
          <div className="flex gap-2 text-xs">
            {resp.engine && (
              <span className="px-2 py-0.5 rounded bg-[#1B1F33] text-white font-medium">
                {resp.engine.startsWith("hybrid_gemini") ? "Hybrid Gemini AI" : "Local SQL/RAG"}
              </span>
            )}
            {resp.mode && (
              <span className="px-2 py-0.5 rounded bg-[var(--accent)] text-white font-medium uppercase">
                {resp.mode}
              </span>
            )}
            {resp.status && (
              <span className="px-2 py-0.5 rounded border border-[var(--border)] bg-[var(--bg)] text-[var(--muted)]">
                {resp.status}
              </span>
            )}
          </div>
          <p className="font-medium text-[var(--text)]">{resp.answer}</p>

          {resp.details && resp.details.length > 0 && (
            <div className="space-y-2 border-t border-[var(--border)] pt-3">
              <p className="text-xs font-semibold text-[var(--muted)]">
                Matching Details ({resp.details.length})
              </p>
              {resp.details.map((d, idx) => (
                <div key={idx} className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-2 last:border-0 text-xs">
                  <div className="flex items-center gap-2 min-w-0">
                    <AppIconBadge appName={d.app_name || d.type} category={d.type === "website" ? "browser" : undefined} />
                    <div className="min-w-0">
                      <p className="font-medium truncate">{d.label}</p>
                      <p className="text-[var(--muted)]">
                        {d.timestamp ? new Date(d.timestamp).toLocaleString() : ""}
                        {d.duration_seconds ? ` · ${fmtHoursMin(d.duration_seconds)}` : ""}
                        {d.path ? ` · ${d.path}` : ""}
                      </p>
                    </div>
                  </div>
                  {d.url && (
                    <button onClick={() => openLocalResource(cfg, "url", d.url!)} className="fb-btn-outline px-2 py-1 text-xs inline-flex items-center gap-1">
                      <ExternalLink className="h-3 w-3" /> Open Link
                    </button>
                  )}
                  {!d.url && d.path && (
                    <button onClick={() => openLocalResource(cfg, "path", d.path!)} className="fb-btn-outline px-2 py-1 text-xs inline-flex items-center gap-1">
                      <ExternalLink className="h-3 w-3" /> Open Path
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function SyncView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const defaultCloudUrl =
    (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_CLOUD_API_URL || "";
  const [cloudUrl, setCloudUrl] = useState(defaultCloudUrl);
  const [jwt, setJwt] = useState("");
  const [out, setOut] = useState<Record<string, unknown> | null>(null);

  if (!connected) {
    return (
      <div className="fb-card p-6 text-sm text-[var(--muted)]">
        Connect to FlowBack (`127.0.0.1:8000`) to inspect the offline-first sync queue and sync to Render Cloud API.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="fb-card p-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <button
            onClick={async () => setOut(await apiRequest(cfg, "/api/v1/sync/status"))}
            className="fb-btn-outline px-4 py-2 text-sm"
          >
            Queue Status
          </button>
          <button
            onClick={async () =>
              setOut(
                await apiRequest(cfg, "/api/v1/sync/enqueue-sessions", {
                  method: "POST",
                  body: JSON.stringify({ device_id: "windows-pc" }),
                })
              )
            }
            className="fb-btn-outline px-4 py-2 text-sm"
          >
            Queue Local Sessions
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-2">
          <input
            value={cloudUrl}
            onChange={(e) => setCloudUrl(e.target.value)}
            placeholder="Render Cloud URL (https://...onrender.com)"
            className="rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm"
          />
          <input
            type="password"
            value={jwt}
            onChange={(e) => setJwt(e.target.value)}
            placeholder="Supabase Access JWT"
            className="rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm"
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={async () =>
              setOut(
                await apiRequest(cfg, "/api/v1/cloud/config", {
                  method: "POST",
                  body: JSON.stringify({ cloud_api_url: cloudUrl, access_token: jwt }),
                })
              )
            }
            className="fb-btn-outline px-4 py-2 text-sm"
          >
            Save Cloud Connection
          </button>
          <button
            onClick={async () =>
              setOut(
                await apiRequest(cfg, "/api/v1/sync/flush", {
                  method: "POST",
                  body: JSON.stringify({ cloud_api_url: cloudUrl, access_token: jwt }),
                })
              )
            }
            className="fb-btn-accent px-4 py-2 text-sm"
          >
            Flush Queue to Cloud
          </button>
        </div>
      </div>
      {out && (
        <pre className="fb-card p-4 text-xs overflow-x-auto bg-[var(--bg)]">
          {JSON.stringify(out, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function SettingsView({
  cfg,
  connected,
  agentStatus,
  onReloadStatus,
}: {
  cfg: LocalApiClientConfig;
  connected: boolean;
  agentStatus: AgentStatus | null;
  onReloadStatus: () => Promise<void>;
}) {
  const [copied, setCopied] = useState(false);
  const [excludedText, setExcludedText] = useState((agentStatus?.excluded_apps || []).join(", "));
  const [intervalSec, setIntervalSec] = useState(String(agentStatus?.capture_interval_seconds ?? 2));
  const [notice, setNotice] = useState("");
  const [updateStatus, setUpdateStatus] = useState("");

  async function checkLatestRelease() {
    setUpdateStatus("Checking GitHub Releases...");
    try {
      const res = await fetch("https://api.github.com/repos/isrujalpatel/FlowBack/releases/latest");
      if (!res.ok) {
        setUpdateStatus("No published release tags yet.");
        return;
      }
      const data = (await res.json()) as { tag_name?: string; html_url?: string };
      setUpdateStatus(`Latest release: ${data.tag_name || "unknown"} — ${data.html_url || ""}`);
    } catch {
      setUpdateStatus("Offline: could not reach GitHub Releases.");
    }
  }

  if (!connected) {
    return (
      <div className="fb-card p-6 text-sm text-[var(--muted)]">
        Connect to FlowBack (`127.0.0.1:8000`) to manage consent, exclusions, extension token, and history.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="fb-card p-5 space-y-3">
        <h3 className="font-semibold">Monitoring Consent & Controls</h3>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={async () => {
              await apiRequest(cfg, "/api/v1/agent/consent", {
                method: "POST",
                body: JSON.stringify({ consent_given: !(agentStatus?.consent_given ?? false) }),
              });
              await onReloadStatus();
            }}
            className="fb-btn-accent px-4 py-2 text-sm"
          >
            {agentStatus?.consent_given ? "Revoke Consent" : "Enable Monitoring"}
          </button>
          <button
            onClick={async () => {
              await apiRequest(cfg, "/api/v1/agent/pause", {
                method: "POST",
                body: JSON.stringify({ paused: !(agentStatus?.paused ?? false) }),
              });
              await onReloadStatus();
            }}
            className="fb-btn-outline px-4 py-2 text-sm"
          >
            {agentStatus?.paused ? "Resume Monitoring" : "Pause Monitoring"}
          </button>
          <button
            onClick={() => {
              navigator.clipboard.writeText(cfg.token);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
            className="fb-btn-outline px-4 py-2 text-sm"
          >
            {copied ? "Copied Extension Token!" : "Copy Extension Token"}
          </button>
        </div>
      </div>

      <div className="fb-card p-5 space-y-3">
        <h3 className="font-semibold">Preferences & Privacy</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs text-[var(--muted)] mb-1">Capture Interval (seconds)</label>
            <input
              value={intervalSec}
              onChange={(e) => setIntervalSec(e.target.value)}
              className="w-full rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-[var(--muted)] mb-1">Excluded Apps (comma-separated)</label>
            <input
              value={excludedText}
              onChange={(e) => setExcludedText(e.target.value)}
              className="w-full rounded-lg border border-[var(--border)] bg-white px-3 py-2 text-sm"
            />
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
          <button
            onClick={async () => {
              const excluded = excludedText
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean);
              await apiRequest(cfg, "/api/v1/agent/preferences", {
                method: "PUT",
                body: JSON.stringify({
                  capture_interval_seconds: Math.max(0.5, Number(intervalSec) || 2.0),
                  excluded_apps: excluded,
                }),
              });
              await onReloadStatus();
              setNotice("Preferences saved.");
            }}
            className="fb-btn-accent px-4 py-2 text-sm"
          >
            Save Preferences
          </button>
          <button
            onClick={async () => {
              if (!window.confirm("Delete all local sessions, events, snapshots, and browser tabs?")) return;
              await apiRequest(cfg, "/api/v1/history", { method: "DELETE" });
              setNotice("Local history deleted.");
            }}
            className="rounded-lg border border-red-600 text-red-700 px-4 py-2 text-sm font-medium"
          >
            Delete All Local History
          </button>
        </div>
        <div className="pt-3 border-t border-[var(--border)] flex flex-wrap items-center gap-3">
          <button onClick={checkLatestRelease} className="fb-btn-outline px-3 py-1.5 text-xs">
            Check for App Updates
          </button>
          {updateStatus && <span className="text-xs text-[var(--muted)]">{updateStatus}</span>}
        </div>
        {notice && <p className="text-xs text-[var(--accent)] font-medium">{notice}</p>}
      </div>
    </div>
  );
}
