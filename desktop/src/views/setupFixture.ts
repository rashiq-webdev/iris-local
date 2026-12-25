// A stand-in for the server in the setup tests: the setup state (jarvis_core/onboarding.py, simplified), the AI Hub
// payload and downloads, and the chat. Every request is recorded so tests can check what was saved and what was not.
import { vi } from "vitest";
import type { JarvisClient } from "../api";
import type { Download, HubView } from "../aiHub";
import { STEP_IDS, type SetupStatus } from "../onboardingApi";
import { HUB } from "./aiHubFixture";

export const idle: Download = HUB.download;
export const running = (percent: number): Download => ({
  ...idle, model: "qwen3.5:0.8b", id: "qwen3.5-0.8b", name: "Qwen3.5 0.8B", running: true, state: "downloading", status: "downloading",
  completed: percent, total: 100, percent, error: null,
});

export function freshStatus(over: Partial<SetupStatus> = {}): SetupStatus {
  return {
    version: 1, level: "standard", intents: [], steps: Object.fromEntries(STEP_IDS.map(id => [id, "pending"])) as SetupStatus["steps"],
    completed: false, needs_setup: true, resume_at: "welcome", model_step: false, live_step: false, source: "new", revision: 0,
    facts: { selected_model: "qwen3.5:9b", paired_devices: 0 }, ...over,
  };
}

export interface Fake {
  client: JarvisClient;
  state: SetupStatus;
  hub: HubView;
  downloads: Download[];
  posts: { path: string; body: Record<string, unknown> }[];
  chat: ReturnType<typeof vi.fn>;
  devices: { devices: unknown[] };
  failSetup: boolean;
}

export function fake(over: { status?: Partial<SetupStatus>; hub?: Partial<HubView>; downloads?: Download[]; reply?: string } = {}): Fake {
  const out = {
    state: freshStatus(over.status), hub: structuredClone({ ...HUB, ...over.hub }) as HubView, downloads: [...(over.downloads ?? [])],
    posts: [] as Fake["posts"], devices: { devices: [] as unknown[] }, failSetup: false,
  } as Fake;
  const root = "/api/v1/ai-hub";
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    const post = init.method === "POST";
    const body = post && typeof init.body === "string" ? JSON.parse(init.body) as Record<string, unknown> : {};
    if (post) out.posts.push({ path, body });
    if (path === "/api/v1/setup/status") return structuredClone(out.state);
    if (path === "/api/v1/setup/update") {
      if (out.failSetup) throw new Error("setup update failed");
      const s = out.state;
      if (body.op === "step") s.steps[body.id as keyof typeof s.steps] = body.state as never;
      if (body.op === "level") s.level = body.level as never;
      if (body.op === "intents") s.intents = body.intents as never;
      if (body.op === "complete") { s.completed = true; s.needs_setup = false; }
      if (body.op === "restart") { s.completed = false; s.needs_setup = true; s.steps = freshStatus().steps; }
      if (body.op === "import_legacy" && body.model_step) { s.completed = true; s.needs_setup = false; }
      s.resume_at = s.completed ? null : STEP_IDS.find(id => s.steps[id] === "pending") ?? null;
      s.revision += 1;
      return structuredClone(s);
    }
    if (path === root) return structuredClone(out.hub);
    if (path === `${root}/downloads` && !post) return { download: out.downloads.length > 1 ? out.downloads.shift() : out.downloads[0] ?? idle, history: [] };
    if (path === `${root}/downloads` && post) {
      if (body.action === "cancel") out.downloads = [{ ...running(40), running: false, state: "cancelled", status: "cancelled" }];
      if (body.action === "retry") out.downloads = [running(41)];
      return { ok: true };
    }
    if (path === "/api/v1/models/choice" && post) { out.hub.selected = String(body.model); return { selected: body.model }; }
    throw new Error(`Unexpected ${init.method ?? "GET"} ${path}`);
  });
  out.chat = vi.fn(async () => ({ reply: over.reply ?? "I can open apps, set reminders and answer questions.", brain: { label: "Qwen3.5 9B" } }));
  out.client = {
    request, chat: out.chat, connectDevices: async () => structuredClone(out.devices),
    remoteAccess: async () => ({ installed: false, running: false, certificates: false, serving: false, address: "", next: [] }),
    phoneAccessSetup: async () => ({ running: false, step: "", message: "", link: "", error: "", done: false }),
    startPairing: async () => ({ code: "123456", expires_in: 300, qr_svg: "" }), cancelPairing: async () => undefined,
  } as unknown as JarvisClient;
  return out;
}
