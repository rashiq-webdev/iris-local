// First-run setup state, kept on the server (jarvis_core/onboarding.py, GET /api/v1/setup/status and POST
// /api/v1/setup/update) so a reinstall or a changed WebView profile never shows setup again to someone who finished it.
// The two old WebView flags (jarvis.onboarding.model-step / live-step) keep working: they are read once, sent to the
// server as "import_legacy", and still written when the first run ends, so an older build and a lost server file agree.
import type { JarvisClient } from "./api";

/** Set once the first-run "Choose your AI model" step was finished or skipped (the original flag; never renamed). */
export const MODEL_STEP_DONE = "jarvis.onboarding.model-step";
/** Set once the optional first-run "Live" voice step was finished or skipped (the original flag; never renamed). */
export const LIVE_STEP_DONE = "jarvis.onboarding.live-step";

/** Persisted step ids, in order. They mirror jarvis_core/onboarding.py STEPS. */
export const STEP_IDS = ["welcome", "intent", "check", "model", "prepare", "voice", "phone", "privacy", "chat", "ready"] as const;
export type StepId = (typeof STEP_IDS)[number];
export type StepState = "pending" | "done" | "skipped";
/** How much detail setup shows. NOT the permission mode (safe / assistant / advanced in Settings). */
export type SetupLevel = "easy" | "standard" | "advanced";
export const LEVELS: SetupLevel[] = ["easy", "standard", "advanced"];
export type Intent = "chat" | "pc" | "voice" | "phone" | "code";

export interface SetupStatus {
  version: number;
  level: SetupLevel;
  intents: Intent[];
  steps: Record<StepId, StepState>;
  completed: boolean;
  needs_setup: boolean;
  resume_at: StepId | null;
  model_step: boolean;
  live_step: boolean;
  source: string;
  revision: number;
  read_only?: boolean;
  recovered?: boolean;
  facts?: { selected_model?: string; paired_devices?: number };
}

type Client = Pick<JarvisClient, "request">;
type Change =
  | { op: "step"; id: StepId; state: StepState }
  | { op: "level"; level: SetupLevel }
  | { op: "intents"; intents: Intent[] }
  | { op: "complete" }
  | { op: "restart" }
  | { op: "import_legacy"; model_step: boolean; live_step: boolean };

export function getSetupStatus(client: Client) {
  return client.request<SetupStatus>("/api/v1/setup/status", { cache: "no-store" });
}

export function changeSetup(client: Client, change: Change) {
  return client.request<SetupStatus>("/api/v1/setup/update", { method: "POST", body: JSON.stringify(change) });
}

function read(key: string) {
  try {
    return window.localStorage.getItem(key) === "done";
  } catch {
    return false;
  }
}

function write(key: string) {
  try {
    window.localStorage.setItem(key, "done");
  } catch {
    // Without storage the old flag is simply not kept; the server state is what counts now.
  }
}

export const legacyModelStepDone = () => read(MODEL_STEP_DONE);
export const legacyLiveStepDone = () => read(LIVE_STEP_DONE);
export const writeLegacyModelStep = () => write(MODEL_STEP_DONE);
export const writeLegacyLiveStep = () => write(LIVE_STEP_DONE);

/** The server's setup state, after handing over the old flags once. Throws on an older server (no such route): the
 *  caller then falls back to the flags alone. */
export async function loadSetup(client: Client): Promise<SetupStatus> {
  if (legacyModelStepDone() || legacyLiveStepDone()) {
    return changeSetup(client, { op: "import_legacy", model_step: legacyModelStepDone(), live_step: legacyLiveStepDone() });
  }
  return getSetupStatus(client);
}

export const isValidLevel = (value: unknown): value is SetupLevel => LEVELS.includes(value as SetupLevel);

const RESUME_EVENT = "iris-resume-setup";
/** Settings > About asks the app to open setup (after "restart" on the server when the person chose to run it again). */
export function requestSetup() {
  window.dispatchEvent(new CustomEvent(RESUME_EVENT));
}
export function onSetupRequest(callback: () => void) {
  window.addEventListener(RESUME_EVENT, callback);
  return () => window.removeEventListener(RESUME_EVENT, callback);
}

/** A status the wizard can run on when the server has no setup route (an older server) or cannot be read. Progress then
 *  lives in memory and the two old flags, exactly as before. */
export function localStatus(): SetupStatus {
  return {
    version: 1, level: "standard", intents: [], steps: Object.fromEntries(STEP_IDS.map(id => [id, "pending"])) as SetupStatus["steps"],
    completed: false, needs_setup: true, resume_at: "welcome", model_step: false, live_step: false, source: "local", revision: 0,
  };
}
