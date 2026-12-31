export interface AppUsageRow {
  app_name: string;
  category?: string;
  event_count: number;
  total_seconds?: number;
  active_seconds?: number;
  idle_seconds?: number;
  measured_seconds?: number;
  estimated_seconds?: number;
}

export interface ProjectUsageRow {
  project_path: string;
  event_count: number;
  active_seconds?: number;
  total_seconds?: number;
  measured_seconds?: number;
  estimated_seconds?: number;
}

export interface SummaryResponse {
  is_synthetic: boolean;
  notice?: string;
  sessions: number;
  activity_events: number;
  app_transitions: number;
  active_seconds: number;
  idle_seconds: number;
  top_apps: AppUsageRow[];
}

export interface AgentStatus {
  consent_given: boolean;
  paused: boolean;
  capture_interval_seconds: number;
  excluded_apps: string[];
  platform: string;
}

export interface LocalApiClientConfig {
  baseUrl: string;
  token: string;
}

export async function readTauriLocalToken(): Promise<string | null> {
  const w = window as unknown as {
    __TAURI_INTERNALS__?: {
      invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
    };
  };
  if (!w.__TAURI_INTERNALS__?.invoke) return null;
  try {
    return await w.__TAURI_INTERNALS__.invoke<string | null>("get_local_token");
  } catch {
    return null;
  }
}

export async function apiRequest<T>(
  cfg: LocalApiClientConfig,
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const headers: Record<string, string> = {
    "X-FlowBack-Token": cfg.token,
    ...(options.body ? { "Content-Type": "application/json" } : {}),
  };
  const res = await fetch(`${cfg.baseUrl}${path}`, { ...options, headers });
  if (!res.ok) {
    throw new Error(`API ${res.status}: ${await res.text()}`);
  }
  return (await res.json()) as T;
}
