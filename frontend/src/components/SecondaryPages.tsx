import { useState } from "react";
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
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6 text-sm text-[#5A544B]">
        Connect to the local FlowBack service (`127.0.0.1:8000`) to capture and restore workspace snapshots.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 flex flex-wrap gap-3 items-center">
        <input
          value={label}
          onChange={(e) => setLabel(e.target.value)}
          placeholder="Snapshot label (optional)"
          className="rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm flex-1 min-w-[200px]"
        />
        <button onClick={createSnapshot} className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
          Capture Snapshot
        </button>
        <button onClick={loadSnapshots} className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
          Refresh List
        </button>
        {msg && <span className="text-xs text-[#D9541E] font-medium">{msg}</span>}
      </div>

      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3">
        <h3 className="font-semibold text-sm">Saved Snapshots ({snapshots.length})</h3>
        {snapshots.map((s) => (
          <div key={s.id} className="flex items-center justify-between border-b border-[#E2DACB] pb-2 last:border-0 text-sm">
            <div>
              <span className="font-medium">{s.label || s.trigger_type}</span>
              <span className="ml-2 text-xs text-[#5A544B]">{new Date(s.captured_at).toLocaleString()}</span>
            </div>
            <button
              onClick={() => loadPreview(s.id)}
              className="rounded-md border border-[#111111]/20 px-3 py-1 text-xs font-medium hover:bg-[#111111] hover:text-[#F3EEE3]"
            >
              Preview Restore
            </button>
          </div>
        ))}
      </div>

      {preview && (
        <div className="rounded-2xl border border-[#D9541E]/40 bg-[#FAF7F1] p-5 space-y-4">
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
                  className="mt-1 accent-[#D9541E]"
                />
                <div>
                  <span className="font-mono text-xs px-1.5 py-0.5 rounded bg-[#E2DACB] mr-2">
                    {item.resource_type}
                  </span>
                  <span className="font-medium">{item.label}</span>
                  <p className="text-xs text-[#5A544B]">{item.reason}</p>
                </div>
              </label>
            ))}
          </div>
          <div className="rounded-lg bg-[#F3EEE3] p-3 text-xs text-[#5A544B] space-y-1">
            {preview.unrestorable_notes.map((n, i) => (
              <p key={i}>• {n}</p>
            ))}
          </div>
          <button
            onClick={confirmRestore}
            className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-semibold"
          >
            Confirm & Restore Selected
          </button>
        </div>
      )}

      {report && (
        <pre className="rounded-2xl bg-[#111111] text-[#F3EEE3] p-4 text-xs overflow-x-auto">
          {JSON.stringify(report, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function MLView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const [statusData, setStatusData] = useState<Record<string, unknown> | null>(null);
  const [predData, setPredData] = useState<Record<string, unknown> | null>(null);
  const [currentApp, setCurrentApp] = useState("Code.exe");

  async function refresh() {
    if (!connected) return;
    const [st, ins] = await Promise.all([
      apiRequest<Record<string, unknown>>(cfg, "/api/v1/ml/status"),
      apiRequest<Record<string, unknown>>(cfg, "/api/v1/ml/insights"),
    ]);
    setStatusData({ ...st, behavior_insights: ins });
  }
  async function train() {
    setStatusData(await apiRequest(cfg, "/api/v1/ml/train", { method: "POST" }));
  }
  async function predict() {
    const now = new Date();
    setPredData(
      await apiRequest(cfg, "/api/v1/ml/predict", {
        method: "POST",
        body: JSON.stringify({
          hour: now.getHours(),
          weekday: (now.getDay() + 6) % 7,
          current_app: currentApp,
          prev_app: "__start__",
          project_ctx: "Unassigned",
          idle_seconds: 0,
        }),
      })
    );
  }

  if (!connected) {
    return (
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6 text-sm text-[#5A544B]">
        Connect to Local API (`127.0.0.1:8000`) to check ML readiness, train Random Forest / Isolation Forest models, and run predictions.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 flex flex-wrap gap-3 items-center">
        <button onClick={refresh} className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
          Check Readiness
        </button>
        <button onClick={train} className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
          Train Models
        </button>
        <input
          value={currentApp}
          onChange={(e) => setCurrentApp(e.target.value)}
          placeholder="Current app"
          className="rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
        />
        <button onClick={predict} className="rounded-lg border border-[#111111] px-4 py-2 text-sm font-medium">
          Predict Next
        </button>
      </div>
      {statusData && (
        <pre className="rounded-2xl bg-[#111111] text-[#F3EEE3] p-4 text-xs overflow-x-auto">
          {JSON.stringify(statusData, null, 2)}
        </pre>
      )}
      {predData && (
        <pre className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-4 text-xs overflow-x-auto">
          {JSON.stringify(predData, null, 2)}
        </pre>
      )}
    </div>
  );
}

export function AssistantView({ cfg, connected }: { cfg: LocalApiClientConfig; connected: boolean }) {
  const [query, setQuery] = useState("");
  const [useOllama, setUseOllama] = useState(false);
  const [resp, setResp] = useState<Record<string, unknown> | null>(null);

  async function ask() {
    if (!query.trim()) return;
    setResp(
      await apiRequest(cfg, "/api/v1/assistant/ask", {
        method: "POST",
        body: JSON.stringify({ query, use_ollama: useOllama }),
      })
    );
  }

  async function reindex() {
    setResp(await apiRequest(cfg, "/api/v1/assistant/index", { method: "POST" }));
  }

  if (!connected) {
    return (
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6 text-sm text-[#5A544B]">
        Connect to Local API (`127.0.0.1:8000`) to search historical sessions with SQL + RAG.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Ask e.g. 'What did I do on 30 December?' or 'How many times did I open YouTube?'"
            className="flex-1 min-w-[260px] rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
          />
          <button onClick={ask} className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-semibold">
            Ask
          </button>
          <button onClick={reindex} className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
            Re-index
          </button>
        </div>
        <label className="inline-flex items-center gap-2 text-xs text-[#5A544B]">
          <input type="checkbox" checked={useOllama} onChange={(e) => setUseOllama(e.target.checked)} className="accent-[#D9541E]" />
          Use optional local Ollama (`127.0.0.1:11434`)
        </label>
      </div>
      {resp && (
        <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3 text-sm">
          <div className="flex gap-2 text-xs">
            {Boolean(resp.mode) && <span className="px-2 py-0.5 rounded bg-[#111111] text-[#F3EEE3]">{String(resp.mode)}</span>}
            {Boolean(resp.status) && <span className="px-2 py-0.5 rounded bg-[#D9541E]/15 text-[#D9541E]">{String(resp.status)}</span>}
          </div>
          <p className="text-[#111111]">{String(resp.answer || JSON.stringify(resp))}</p>
          {Array.isArray(resp.sources) && resp.sources.length > 0 && (
            <div className="pt-2 border-t border-[#E2DACB] space-y-1 text-xs text-[#5A544B]">
              <strong className="text-[#111111]">Source Sessions:</strong>
              {resp.sources.map((s: Record<string, unknown>, idx: number) => (
                <div key={idx} className="font-mono">
                  {String(s.session_id)} · {String(s.primary_project || "")} · {String(s.started_at || "")}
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
  const [cloudUrl, setCloudUrl] = useState("");
  const [jwt, setJwt] = useState("");
  const [out, setOut] = useState<Record<string, unknown> | null>(null);

  async function checkStatus() {
    setOut(await apiRequest(cfg, "/api/v1/sync/status"));
  }
  async function enqueue() {
    setOut(
      await apiRequest(cfg, "/api/v1/sync/enqueue-sessions", {
        method: "POST",
        body: JSON.stringify({ device_id: "windows-pc" }),
      })
    );
  }
  async function flush() {
    setOut(
      await apiRequest(cfg, "/api/v1/sync/flush", {
        method: "POST",
        body: JSON.stringify({ cloud_api_url: cloudUrl, access_token: jwt }),
      })
    );
  }

  if (!connected) {
    return (
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6 text-sm text-[#5A544B]">
        Connect to Local API (`127.0.0.1:8000`) to inspect the offline-first sync queue and push selected sessions to your Render Cloud API.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3">
        <div className="flex flex-wrap gap-2">
          <button onClick={checkStatus} className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm">
            Queue Status
          </button>
          <button onClick={enqueue} className="rounded-lg border border-[#111111] px-4 py-2 text-sm">
            Queue Local Sessions
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-2">
          <input
            value={cloudUrl}
            onChange={(e) => setCloudUrl(e.target.value)}
            placeholder="Render Cloud URL (https://...onrender.com)"
            className="rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
          />
          <input
            type="password"
            value={jwt}
            onChange={(e) => setJwt(e.target.value)}
            placeholder="Supabase Access JWT"
            className="rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
          />
        </div>
        <button onClick={flush} className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-semibold">
          Flush Queue to Cloud
        </button>
      </div>
      {out && (
        <pre className="rounded-2xl bg-[#111111] text-[#F3EEE3] p-4 text-xs overflow-x-auto">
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
  const [excludedText, setExcludedText] = useState(
    (agentStatus?.excluded_apps || []).join(", ")
  );
  const [intervalSec, setIntervalSec] = useState(
    String(agentStatus?.capture_interval_seconds ?? 2)
  );
  const [notice, setNotice] = useState("");
  const [updateStatus, setUpdateStatus] = useState("");

  async function checkLatestRelease() {
    setUpdateStatus("Checking GitHub Releases...");
    try {
      const res = await fetch("https://api.github.com/repos/isrujalpatel/FlowBack/releases/latest");
      if (!res.ok) {
        setUpdateStatus("No published release tags yet (push a v* tag to publish).");
        return;
      }
      const data = (await res.json()) as { tag_name?: string; html_url?: string };
      setUpdateStatus(`Latest release: ${data.tag_name || "unknown"} — ${data.html_url || ""}`);
    } catch {
      setUpdateStatus("Could not reach GitHub Releases (offline).");
    }
  }

  async function toggleConsent(nextVal: boolean) {
    await apiRequest(cfg, "/api/v1/agent/consent", {
      method: "POST",
      body: JSON.stringify({ consent_given: nextVal }),
    });
    await onReloadStatus();
  }

  async function togglePause(nextVal: boolean) {
    await apiRequest(cfg, "/api/v1/agent/pause", {
      method: "POST",
      body: JSON.stringify({ paused: nextVal }),
    });
    await onReloadStatus();
  }

  async function savePrefs() {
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
  }

  async function deleteHistory() {
    if (!window.confirm("Delete all locally recorded sessions, events, snapshots, and tabs?")) {
      return;
    }
    await apiRequest(cfg, "/api/v1/history", { method: "DELETE" });
    setNotice("Local activity history deleted.");
  }

  function copyToken() {
    navigator.clipboard.writeText(cfg.token);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  if (!connected) {
    return (
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-6 text-sm text-[#5A544B]">
        Connect to Local API (`127.0.0.1:8000`) to manage consent, exclusions, extension pairing token, and history deletion.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3">
        <h3 className="font-semibold">Monitoring Consent & Controls</h3>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={() => toggleConsent(!(agentStatus?.consent_given ?? false))}
            className="rounded-lg bg-[#D9541E] text-[#F3EEE3] px-4 py-2 text-sm font-semibold"
          >
            {agentStatus?.consent_given ? "Revoke Monitoring Consent" : "Grant Monitoring Consent"}
          </button>
          <button
            onClick={() => togglePause(!(agentStatus?.paused ?? false))}
            className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm font-medium"
          >
            {agentStatus?.paused ? "Resume Monitoring" : "Pause Monitoring"}
          </button>
          <button
            onClick={copyToken}
            className="rounded-lg border border-[#111111] px-4 py-2 text-sm font-medium"
          >
            {copied ? "Copied Extension Token!" : "Copy Local API Token (for Browser Extension)"}
          </button>
        </div>
      </div>

      <div className="rounded-2xl border border-[#E2DACB] bg-[#FAF7F1] p-5 space-y-3">
        <h3 className="font-semibold">Capture Interval & Excluded Apps</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block text-xs text-[#5A544B] mb-1">Capture Interval (seconds)</label>
            <input
              value={intervalSec}
              onChange={(e) => setIntervalSec(e.target.value)}
              className="w-full rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-[#5A544B] mb-1">Excluded Apps (comma-separated)</label>
            <input
              value={excludedText}
              onChange={(e) => setExcludedText(e.target.value)}
              className="w-full rounded-lg border border-[#E2DACB] bg-white px-3 py-2 text-sm"
            />
          </div>
        </div>
        <div className="flex items-center justify-between pt-2">
          <button onClick={savePrefs} className="rounded-lg bg-[#111111] text-[#F3EEE3] px-4 py-2 text-sm font-medium">
            Save Preferences
          </button>
          <button onClick={deleteHistory} className="rounded-lg border border-red-600 text-red-700 px-4 py-2 text-sm font-medium">
            Delete All Local History
          </button>
        </div>
        <div className="pt-2 border-t border-[#E2DACB] flex flex-wrap items-center gap-3">
          <button onClick={checkLatestRelease} className="rounded-lg border border-[#111111] px-3 py-1.5 text-xs font-medium">
            Check for App Updates (GitHub Releases)
          </button>
          {updateStatus && <span className="text-xs text-[#5A544B]">{updateStatus}</span>}
        </div>
        {notice && <p className="text-xs text-[#D9541E] font-medium">{notice}</p>}
      </div>
    </div>
  );
}
