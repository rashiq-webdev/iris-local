// Jarvis Live's optional one-step setup (server: jarvis_server/live_setup.py): status, start, cancel, remove, and
// the --setup-live launch flag that the Windows installer's optional "Set up Jarvis Live" answer passes to the app.
import type { JarvisClient } from "./api";

type Client = Pick<JarvisClient, "request">;
export type LiveAction = "start" | "cancel" | "remove";

export interface LiveStepInfo {
  id: string;
  label: string;
  state?: "waiting" | "running" | "done" | "failed";
  detail?: string;
}

export interface LiveJob {
  phase: "idle" | "running" | "done" | "error" | "cancelled";
  step?: string;
  label?: string;
  percent?: number;
  detail?: string;
  error?: string;
  steps?: LiveStepInfo[];
  checks?: { check: string; ok: boolean; detail: string }[];
}

export interface LiveComponent {
  state: "missing" | "present" | "verified" | "mismatch";
  origin: "setup" | "other" | null;
}

export interface LivePlan {
  steps: LiveStepInfo[];
  downloads: { what: string; bytes?: number; approx_bytes?: number; from?: string; url?: string }[];
  places: { server: string; config: string; packages: string };
  licences: string[];
  notes: string[];
}

export interface LiveSetupStatus {
  job: LiveJob;
  components: { server: LiveComponent; packages: LiveComponent; config: LiveComponent };
  ready: boolean;
  enabled: boolean;
  removable: boolean;
  plan: LivePlan;
}

export function getLiveSetup(client: Client, signal?: AbortSignal): Promise<LiveSetupStatus> {
  return client.request<LiveSetupStatus>("/api/v1/live/setup", { method: "GET", signal, cache: "no-store" });
}

export function changeLiveSetup(client: Client, action: LiveAction): Promise<unknown> {
  return client.request("/api/v1/live/setup", {
    method: "POST",
    body: JSON.stringify({ action, confirmed: action !== "cancel" }),
  });
}

/** The one-shot launch flags from the app shell; null outside Tauri. */
export async function launchFlags(): Promise<{ setup_live: boolean } | null> {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<{ setup_live: boolean }>("launch_flags");
  } catch {
    return null;
  }
}

/** Calls `onRequest` when the app is started again with --setup-live while it is already open. */
export function onSetupLiveRequest(onRequest: () => void): () => void {
  let stop: (() => void) | undefined;
  let closed = false;
  import("@tauri-apps/api/event")
    .then(({ listen }) => listen("jarvis-open-live-setup", onRequest))
    .then((unlisten) => { if (closed) unlisten(); else stop = unlisten; })
    .catch(() => undefined);
  return () => { closed = true; stop?.(); };
}
