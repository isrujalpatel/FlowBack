export interface AppUsageRow {
  app_name: string;
  event_count: number;
  total_seconds: number;
  active_seconds?: number;
}

export interface ProjectUsageRow {
  project_path: string;
  event_count: number;
  total_seconds: number;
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

export interface LocalApiClientConfig {
  baseUrl: string;
  token: string;
}

export async function fetchLocalJson<T>(
  cfg: LocalApiClientConfig,
  path: string
): Promise<T> {
  const res = await fetch(`${cfg.baseUrl}${path}`, {
    headers: {
      "X-FlowBack-Token": cfg.token,
    },
  });
  if (!res.ok) {
    throw new Error(`API ${res.status}: ${await res.text()}`);
  }
  return (await res.json()) as T;
}
