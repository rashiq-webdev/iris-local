// The Iris Desktop client for /api/v1 (Iris 2.0 milestone 6.1).
// Sign-in: the Rust side reads the local token (only this Windows account can read it); we trade it for a desktop
// session and keep that in memory only. Every action goes through the same server rules as the HUD and the phone.
import type { VoiceStatus } from "./views/VoiceLock";
import type { AddressCheck, AltCheck, AltGenerated, AltStatus, CallsOverview, ChatSession, ChatSessionSummary, ChatStreamEvent, ClipboardState, ConnectDevice, ConnectDevices, DeepBrainStatus, DevProcess, Device, FileShare, FileShares, InstallStatus, KeysStatus, LanStatus, PinAccess, MemoryHit, MemoryOverview, MirrorStream, ModelInfo, PhoneAccessJob, PhoneAddresses, PairingStart, PhoneNotifications, RemoteAccess, RemindersOverview, SecurityReport, Status, Task, TaskEvent, TurnResult, VoiceAnswer } from "./types";
import type { OtherPc, OtherPcInfo, OtherPcItem, OtherPcLook, OtherPcShare } from "./types";
import type { PrivacyStatus as BasePrivacyStatus, UpdateCheck } from "./types";
import { BRAND } from "./branding";

export interface PrivacyStatus extends BasePrivacyStatus {
  audio_muted: boolean;
  pending_restore: boolean;
}

export type InputShareEdge = "left" | "right" | "top" | "bottom";

export interface InputShareStatus {
  phase: string;
  device?: string;
}

export const BASE = "http://127.0.0.1:8765";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type TokenSource = () => Promise<string>;
type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;
type SocketFactory = (url: string) => WebSocket;

async function tauriToken(): Promise<string> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<string>("local_token");
}

/** One message of a PC's live screen: `tiles` are [x, y, width, height, bytes] in a picture of w x h (0 x 0: one whole picture). */
export interface PcPicture { w: number; h: number; full: boolean; tiles: number[][] }

export interface PhoneWatch {
  send: (command: Record<string, unknown>) => void;
  close: () => void;
}

export class IrisClient {
  private session = "";

  constructor(
    private base: string = BASE,
    private token: TokenSource = tauriToken,
    private fetcher: Fetcher = (input, init) => fetch(input, init),
    private socket: SocketFactory = (url) => new WebSocket(url),
  ) {}

  get signedIn(): boolean {
    return this.session !== "";
  }

  async health(): Promise<{ ok: boolean; api: number; build?: string; version?: string }> {
    const reply = await this.fetcher(`${this.base}/api/v1/health`);
    if (!reply.ok) throw new ApiError(reply.status, `${BRAND.assistant} answered, but not as expected.`);
    return reply.json();
  }

  async signIn(): Promise<void> {
    const token = await this.token();
    const reply = await this.fetcher(`${this.base}/api/v1/session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    });
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok || !data.session) throw new ApiError(reply.status, data.error ?? "Sign-in failed.");
    this.session = data.session;
  }

  async request<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
    return (await this.requestResponse(path, init, retry)).json().catch(() => ({}));
  }

  /** A signed-in request; on 401 (the server restarted with a new PIN, or the session expired) sign in once more. */
  private async requestResponse(path: string, init: RequestInit, retry = true): Promise<Response> {
    if (!this.session) await this.signIn();
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${this.session}`);
    if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    const reply = await this.fetcher(`${this.base}${path}`, { ...init, headers });
    if (reply.status === 401 && retry) {
      this.session = "";
      void reply.body?.cancel().catch(() => {});
      return this.requestResponse(path, init, false);
    }
    if (!reply.ok) {
      const data = await reply.json().catch(() => ({}));
      throw new ApiError(reply.status, data?.error ?? `${BRAND.assistant} returned ${reply.status}.`);
    }
    return reply;
  }

  status(): Promise<Status> {
    return this.request<Status>("/api/v1/status");
  }

  checkUpdates(): Promise<UpdateCheck> {
    return this.request<UpdateCheck>("/api/v1/updates", { cache: "no-store" });
  }

  keys(): Promise<KeysStatus> {
    return this.request<KeysStatus>("/api/v1/settings/keys");
  }

  changeKeys(body:
    | { action: "set"; name: KeysStatus["keys"][number]["name"]; value: string }
    | { action: "remove"; name: KeysStatus["keys"][number]["name"] }
    | { action: "endpoint"; url: string }
    | { action: "custom_endpoint"; url: string; model?: string; tools?: boolean; confirmed?: boolean }
  ): Promise<KeysStatus> {
    return this.request<KeysStatus>("/api/v1/settings/keys", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  chat(text: string, options: { speak?: boolean; lang?: string } = {}): Promise<TurnResult> {
    return this.request("/api/v1/chat", {
      method: "POST",
      body: JSON.stringify({ text, speak: options.speak === true, lang: options.lang ?? "en" }),
    });
  }

  async chatStream(
    text: string,
    options: { speak?: boolean; lang?: string; brain?: "deep"; chatId?: string },
    onEvent: (event: ChatStreamEvent) => void,
  ): Promise<TurnResult> {
    const reply = await this.requestResponse("/api/v1/chat/stream", {
      method: "POST",
      // brain "deep": only when the user ticked Deep (the server refuses if Colibri isn't running; never automatic)
      body: JSON.stringify({ text, speak: options.speak === true, lang: options.lang ?? "en",
        ...(options.brain ? { brain: options.brain } : {}), ...(options.chatId ? { chat_id: options.chatId } : {}) }),
    });

    function readLines(lines: string[]): TurnResult | undefined {
      for (const line of lines) {
        if (!line.trim()) continue;
        let event: ChatStreamEvent;
        try {
          event = JSON.parse(line);
        } catch {
          throw new ApiError(reply.status, `${BRAND.assistant} sent an invalid chat update.`);
        }
        onEvent(event);
        if (event.type === "error") throw new ApiError(reply.status, event.error);
        if (event.type === "done") {
          const { type, ...result } = event;
          return result;
        }
      }
    }

    if (!reply.body) {
      const result = readLines((await reply.text()).split("\n"));
      if (result) return result;
    } else {
      const reader = reply.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) {
            const result = readLines((pending + decoder.decode()).split("\n"));
            if (result) return result;
            break;
          }
          pending += decoder.decode(value, { stream: true });
          const lines = pending.split("\n");
          pending = lines.pop() ?? "";
          const result = readLines(lines);
          if (result) return result;
        }
      } finally {
        void reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    }
    throw new ApiError(reply.status, "The chat reply ended before it was complete.");
  }

  stopChat(): Promise<{ ok: boolean; stopped: boolean }> {
    return this.request("/api/v1/chat/stop", { method: "POST", body: "{}" });
  }

  /** A spoken request: 16 kHz 16-bit mono PCM. */
  voice(pcm: ArrayBuffer, lang = "en", chatId = ""): Promise<TurnResult> {
    return this.request(`/api/v1/voice?lang=${encodeURIComponent(lang)}${chatId ? `&chat_id=${encodeURIComponent(chatId)}` : ""}`, {
      method: "POST",
      body: pcm,
      headers: { "Content-Type": "application/octet-stream" },
    });
  }

  /** The chats kept on this PC, newest first. `enabled` is false when the owner turned history off. */
  chatSessions(): Promise<{ enabled: boolean; sessions: ChatSessionSummary[] }> {
    return this.request("/api/v1/chat/sessions", { cache: "no-store" });
  }

  chatSession(id: string): Promise<ChatSession> {
    return this.request(`/api/v1/chat/sessions/${encodeURIComponent(id)}`, { cache: "no-store" });
  }

  /** Make Iris remember a kept chat's last exchanges so the next message carries on from it. */
  resumeChat(id: string): Promise<{ ok: boolean; remembered: number }> {
    return this.request(`/api/v1/chat/sessions/${encodeURIComponent(id)}/resume`, { method: "POST", body: "{}" });
  }

  deleteChat(id: string): Promise<{ ok: boolean; deleted: number }> {
    return this.request(`/api/v1/chat/sessions/${encodeURIComponent(id)}/delete`, { method: "POST", body: "{}" });
  }

  deleteAllChats(): Promise<{ ok: boolean; deleted: number }> {
    return this.request("/api/v1/chat/sessions/delete-all", { method: "POST", body: JSON.stringify({ confirmed: true }) });
  }

  /** The rest of a long spoken reply (base64 WAV, or "" when there is none). */
  async moreAudio(token: string): Promise<string> {
    try {
      return (await this.request<{ audio: string }>(`/api/v1/voice/more?token=${encodeURIComponent(token)}`)).audio;
    } catch {
      return "";
    }
  }

  approve(id: string, allow: boolean): Promise<{ ok: boolean }> {
    return this.request("/api/v1/approve", { method: "POST", body: JSON.stringify({ id, allow }) });
  }

  /** Answer the waiting approval by voice (Live call): only the owner's clear yes/no counts (voice lock). */
  approveVoice(pcm: ArrayBuffer, id: string, lang = "en"): Promise<VoiceAnswer> {
    return this.request(`/api/v1/approve/voice?id=${encodeURIComponent(id)}&lang=${encodeURIComponent(lang)}`, {
      method: "POST",
      body: pcm,
      headers: { "Content-Type": "application/octet-stream" },
    });
  }

  stop(): Promise<{ ok: boolean; paused: boolean }> {
    return this.request("/api/v1/stop", { method: "POST" });
  }

  async tasks(): Promise<Task[]> {
    return (await this.request<{ tasks: Task[] }>("/api/v1/tasks")).tasks;
  }

  task(id: string): Promise<{ task: Task; events: TaskEvent[] }> {
    return this.request(`/api/v1/tasks/${encodeURIComponent(id)}`);
  }

  cancelTask(id: string): Promise<{ ok: boolean }> {
    return this.request(`/api/v1/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" });
  }

  answerTask(id: string, approvalId: string, allow: boolean): Promise<{ ok: boolean }> {
    return this.request(`/api/v1/tasks/${encodeURIComponent(id)}/answer`, {
      method: "POST",
      body: JSON.stringify({ approval_id: approvalId, allow }),
    });
  }

  /** Answer a Claude Code / Codex prompt: a choice ("allow", "deny", ...) or, for questions, the answers. */
  answerAgent(id: string, answer: { decision?: string; message?: string; answers?: Record<string, string | string[]> }) {
    return this.request<{ ok: boolean }>("/api/v1/agents/answer", { method: "POST", body: JSON.stringify({ id, ...answer }) });
  }

  /** Send to a Claude Code session; the caller has shown the user the message and they confirmed. */
  claudeSend(session: string, message: string, idleAction: "" | "wait" | "copy" = "") {
    return this.request<{ ok: boolean; needs_choice?: boolean; delivery?: string; error?: string }>("/api/v1/claude/send", {
      method: "POST",
      body: JSON.stringify({ session, message, idle_action: idleAction, confirmed: true }),
    });
  }

  claudeStart(task: string) {
    return this.request<{ ok: boolean; error?: string }>("/api/v1/claude/start", {
      method: "POST",
      body: JSON.stringify({ task, confirmed: true }),
    });
  }

  codexSend(session: string, message: string) {
    return this.request<{ ok: boolean; output?: string }>("/api/v1/codex/send", {
      method: "POST",
      body: JSON.stringify({ session, message, confirmed: true }),
    });
  }

  async devProcesses(): Promise<DevProcess[]> {
    return (await this.request<{ managed_processes: DevProcess[] }>("/api/v1/dev/processes")).managed_processes;
  }

  devOutput(name: string) {
    return this.request<{ output: string; running: boolean }>(`/api/v1/dev/processes/${encodeURIComponent(name)}/output`);
  }

  devStop(name: string) {
    return this.request<{ ok: boolean }>(`/api/v1/dev/processes/${encodeURIComponent(name)}/stop`, {
      method: "POST",
      body: JSON.stringify({ confirmed: true }),
    });
  }

  /** One of the HUD's controls: brain_set, scope_set (with confirmed for "all"), wake_set, keep_awake_on/off,
   *  pause, resume. */
  control(action: string, extra: Record<string, unknown> = {}) {
    return this.request<{ ok: boolean }>("/api/v1/control", { method: "POST", body: JSON.stringify({ action, ...extra }) });
  }

  secureScreen() {
    return this.request<import("./views/SecureScreen").SecureScreenStatus>("/api/v1/settings/secure-screen");
  }

  setSecureScreenControl(on: boolean, confirmed = false) {
    return this.request<{ ok: boolean; on: boolean }>("/api/v1/settings/secure-screen-control", {
      method: "POST",
      body: JSON.stringify({ on, confirmed }),
    });
  }

  /** Install or repair the PC's unlock helper: Windows' administrator prompt opens on this PC. */
  setupUnlock() {
    return this.request<{ ok: boolean; detail: string }>("/api/v1/settings/unlock-setup", {
      method: "POST",
      body: JSON.stringify({ confirmed: true }),
    });
  }

  /** Open the enrolment window on this PC (Windows' administrator prompt, then the fingerprint the phone shows). */
  enrolPhone(remove = false, showKey = false) {
    return this.request<{ ok: boolean; detail: string }>("/api/v1/settings/unlock-enrol", {
      method: "POST",
      body: JSON.stringify({ confirmed: true, remove, showKey }),
    });
  }

  setSecureScreen(on: boolean, confirmed = false) {
    return this.request<{ ok: boolean; on: boolean }>("/api/v1/settings/secure-screen", {
      method: "POST",
      body: JSON.stringify({ on, confirmed }),
    });
  }

  videoEngine() {
    return this.request<import("./views/VideoEngine").VideoEngineStatus>("/api/v1/settings/video-engine");
  }

  setVideoEngine(engine: "python" | "auto" | "rust", confirmed = false) {
    return this.request<import("./views/VideoEngine").VideoEngineStatus>("/api/v1/settings/video-engine", {
      method: "POST",
      body: JSON.stringify({ engine, confirmed }),
    });
  }

  actMode() {
    return this.request<import("./views/ActMode").ActModeStatus>("/api/v1/settings/act-mode");
  }

  setActMode(actMode: "drive" | "background" | "guide" | "dry_run", confirmed = false) {
    return this.request<import("./views/ActMode").ActModeStatus>("/api/v1/settings/act-mode", {
      method: "POST",
      body: JSON.stringify({ act_mode: actMode, confirmed }),
    });
  }

  setLocalOnly(on: boolean, confirmed = false) {
    return this.request<{ ok: boolean; local_only_mode: boolean }>("/api/v1/settings/local-only", {
      method: "POST",
      body: JSON.stringify({ on, confirmed }),
    });
  }

  setMode(mode: string, confirmed = false) {
    return this.request<{ ok: boolean; mode: string }>("/api/v1/settings/mode", {
      method: "POST",
      body: JSON.stringify({ mode, confirmed }),
    });
  }

  security() {
    return this.request<SecurityReport>("/api/v1/security");
  }

  async devices(): Promise<Device[]> {
    return (await this.request<{ devices: Device[] }>("/api/v1/devices")).devices;
  }

  revokeDevice(id: string) {
    return this.request<{ ok: boolean }>("/api/v1/devices/revoke", { method: "POST", body: JSON.stringify({ id }) });
  }

  models() {
    return this.request<ModelInfo>("/api/v1/models");
  }

  unloadModel(model: string) {
    return this.request<{ ok: boolean }>("/api/v1/models/unload", { method: "POST", body: JSON.stringify({ model }) });
  }

  /** The optional Colibri deep brain: status, and start (the caller asked the user first) / stop. */
  installStatus() {
    return this.request<InstallStatus>("/api/v1/models/install");
  }

  installModel(model: string) {
    return this.request<InstallStatus>("/api/v1/models/install", {
      method: "POST",
      body: JSON.stringify({ model, confirmed: true }),
    });
  }

  deepBrain() {
    return this.request<DeepBrainStatus>("/api/v1/models/deep");
  }

  setDeepBrain(action: "start" | "stop") {
    return this.request<{ ok: boolean; running: boolean }>("/api/v1/models/deep", {
      method: "POST",
      body: JSON.stringify(action === "start" ? { action, confirmed: true } : { action }),
    });
  }

  memory() {
    return this.request<MemoryOverview>("/api/v1/memory");
  }

  async searchMemory(query: string): Promise<MemoryHit[]> {
    return (await this.request<{ results: MemoryHit[] }>("/api/v1/memory/search", {
      method: "POST",
      body: JSON.stringify({ query }),
    })).results;
  }

  forgetNote(id: number) {
    return this.request<{ forgotten: boolean }>("/api/v1/memory/forget", {
      method: "POST",
      body: JSON.stringify({ id, confirmed: true }),
    });
  }

  memoryFolder(action: "add" | "remove", path: string) {
    return this.request<{ ok: boolean; indexed?: Record<string, number> }>("/api/v1/memory/folders", {
      method: "POST",
      body: JSON.stringify({ action, path }),
    });
  }

  reminders() {
    return this.request<RemindersOverview>("/api/v1/reminders");
  }

  addReminder(when: string, message: string, repeat: string) {
    return this.request<{ ok: boolean }>("/api/v1/reminders/add", { method: "POST", body: JSON.stringify({ when, message, repeat }) });
  }

  reminderAction(id: number, action: "pause" | "resume" | "delete") {
    return this.request<{ ok: boolean }>(`/api/v1/reminders/${id}/action`, { method: "POST", body: JSON.stringify({ action }) });
  }

  deleteWatch(id: number) {
    return this.request<{ ok: boolean }>(`/api/v1/watches/${id}/delete`, { method: "POST" });
  }

  preferences() {
    return this.request<{ enabled: boolean; items: Record<string, string> }>("/api/v1/preferences");
  }

  setPreference(name: string, value: string) {
    return this.request<{ ok: boolean }>("/api/v1/preferences/set", { method: "POST", body: JSON.stringify({ name, value }) });
  }

  forgetPreference(name: string) {
    return this.request<{ removed: boolean }>("/api/v1/preferences/forget", { method: "POST", body: JSON.stringify({ name }) });
  }

  preferencesEnabled(on: boolean) {
    return this.request<{ ok: boolean }>("/api/v1/preferences/enabled", { method: "POST", body: JSON.stringify({ on }) });
  }

  approvedFolder(action: "add" | "remove", path: string) {
    return this.request<{ approved_roots: string[] }>("/api/v1/settings/roots", { method: "POST", body: JSON.stringify({ action, path }) });
  }

  setGrants(grants: string[]) {
    return this.request<{ grants: string[] }>("/api/v1/settings/grants", { method: "POST", body: JSON.stringify({ grants }) });
  }

  voiceStatus() {
    return this.request<VoiceStatus>("/api/v1/voice/status");
  }

  /** One teaching phrase (16 kHz 16-bit mono PCM) for this PC's voiceprint. */
  voiceEnroll(index: number, pcm: ArrayBuffer) {
    return this.request<{ ok: boolean }>(`/api/v1/voice/enroll?index=${index}`, {
      method: "POST",
      body: pcm,
      headers: { "Content-Type": "application/octet-stream" },
    });
  }

  voiceSave() {
    return this.request<VoiceStatus>("/api/v1/voice/save", { method: "POST" });
  }

  voiceLock(action: "on" | "off" | "reset_desktop") {
    return this.request<VoiceStatus>("/api/v1/voice/lock", { method: "POST", body: JSON.stringify({ action }) });
  }

  /** Privacy Mode on this PC (Connect C4). */
  privacyStatus() {
    return this.request<PrivacyStatus>("/api/v1/connect/privacy");
  }

  /** Turn Privacy Mode on (the caller showed what happens and the user confirmed) or off (screens back, Windows locks). */
  setPrivacy(on: boolean) {
    return this.request<PrivacyStatus & { ok: boolean }>("/api/v1/connect/privacy", {
      method: "POST",
      body: JSON.stringify(on ? { on, confirmed: true } : { on }),
    });
  }

  connectDevices() {
    return this.request<ConnectDevices>("/api/v1/connect/devices");
  }

  /** The owner's changes to one device (name, type, trusted, preferred, grants). */
  /** Start pairing a new device: a 6-digit code and a QR code, valid for a few minutes (Connect C2). */
  startPairing() {
    return this.request<PairingStart>("/api/v1/connect/pair/start", { method: "POST", body: "{}" });
  }

  /** Continuity (Connect C9): send a link, text or file, ring, or media control to a device. "sent" = queued. */
  sendToDevice(device: string, body: Record<string, unknown>) {
    return this.request<{ ok: boolean; sent: boolean }>("/api/v1/connect/continuity/send", {
      method: "POST",
      body: JSON.stringify({ device, ...body }),
    });
  }

  /** Calls and replies (Connect C10): each phone's call state and how the last command went. */
  callsOverview() {
    return this.request<CallsOverview>("/api/v1/connect/calls");
  }

  /** dial | answer | decline | hangup | reply. "sent" means queued (the phone's switch and permissions decide). */
  callCommand(device: string, body: Record<string, unknown>) {
    return this.request<{ ok: boolean; sent: boolean }>("/api/v1/connect/calls", {
      method: "POST",
      body: JSON.stringify({ device, ...body }),
    });
  }

  inputShareStatus() {
    return this.request<InputShareStatus>("/api/v1/connect/input", { cache: "no-store" });
  }

  startInputShare(device: string, edge: InputShareEdge) {
    return this.request<InputShareStatus>("/api/v1/connect/input/start", {
      method: "POST",
      body: JSON.stringify({ device, edge }),
    });
  }

  stopInputShare() {
    return this.request<InputShareStatus>("/api/v1/connect/input/stop", { method: "POST" });
  }

  /** PC sound on paired phones (Connect C13, this PC only). */
  pcAudioSettings() {
    return this.request<{ enabled: boolean }>("/api/v1/connect/audio/settings", { cache: "no-store" });
  }

  setPcAudio(enabled: boolean) {
    return this.request<{ enabled: boolean }>("/api/v1/connect/audio/settings", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
  }

  pcCamSettings() {
    return this.request<{ enabled: boolean }>("/api/v1/connect/camera/settings", { cache: "no-store" });
  }

  setPcCam(enabled: boolean) {
    return this.request<{ enabled: boolean }>("/api/v1/connect/camera/settings", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
  }

  pcMicSettings() {
    return this.request<{ enabled: boolean }>("/api/v1/connect/mic/settings", { cache: "no-store" });
  }

  setPcMic(enabled: boolean) {
    return this.request<{ enabled: boolean }>("/api/v1/connect/mic/settings", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    });
  }

  /** Phones mirroring their screen now (Connect C8). */
  mirrorStatus() {
    return this.request<{ streams: MirrorStream[] }>("/api/v1/connect/mirror");
  }

  /** Watch one phone's screen: frames come in (header + H.264), control goes out. */
  watchPhone(device: string, handlers: {
    onFrame: (head: Record<string, unknown>, payload: Uint8Array) => void | Promise<void>;
    onRefused: (why: string) => void;
    onClose: (reason: string) => void;
  }): PhoneWatch {
    const ws = this.socket(`${this.base.replace(/^http/, "ws")}/api/v1/connect/mirror/view`);
    ws.binaryType = "arraybuffer";
    let chain = Promise.resolve();
    ws.onopen = () => ws.send(JSON.stringify({ session: this.session, device }));
    ws.onmessage = (event) => {
      if (typeof event.data === "string") {
        const message = JSON.parse(event.data);
        if (message.type === "refused") handlers.onRefused(String(message.why));
        return;
      }
      const data = event.data as ArrayBuffer;
      const size = new DataView(data).getUint32(0);
      const head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, size)));
      const payload = new Uint8Array(data, 4 + size);
      chain = chain.then(() => handlers.onFrame(head, payload)).catch(() => undefined);
    };
    ws.onclose = (event) => handlers.onClose(event.reason);
    return {
      send: (command) => { if (ws.readyState === 1) ws.send(JSON.stringify(command)); },
      close: () => { ws.onclose = null; ws.close(); },
    };
  }

  /** Other PCs this one is paired with (Iris Connect, PC to PC). The local server does the talking (jarvis_core/pc_link.py). */
  otherPcs() {
    return this.request<{ pcs: OtherPc[]; max: number }>("/api/v1/connect/pcs");
  }

  findPcs() {
    return this.request<{ found: { address: string; saved: boolean }[] }>("/api/v1/connect/pcs/find");
  }

  lookAtPc(address: string) {
    return this.request<OtherPcLook>("/api/v1/connect/pcs/look", { method: "POST", body: JSON.stringify({ address }) });
  }

  pairWithPc(body: { address: string; code: string; name: string; fingerprint: string }) {
    return this.request<{ ok: boolean; pc: OtherPc }>("/api/v1/connect/pcs/pair", { method: "POST", body: JSON.stringify(body) });
  }

  otherPcInfo(id: string) {
    return this.request<OtherPcInfo>(`/api/v1/connect/pcs/${encodeURIComponent(id)}`);
  }

  renameOtherPc(id: string, name: string) {
    return this.request<{ ok: boolean }>(`/api/v1/connect/pcs/${encodeURIComponent(id)}/change`, {
      method: "POST", body: JSON.stringify({ action: "rename", name }) });
  }

  removeOtherPc(id: string) {
    return this.request<{ ok: boolean; told: boolean }>(`/api/v1/connect/pcs/${encodeURIComponent(id)}/change`, {
      method: "POST", body: JSON.stringify({ action: "remove" }) });
  }

  otherPcFiles(id: string, share = "", path = "") {
    const where = share ? `?${new URLSearchParams({ share, path })}` : "";
    return this.request<{ shares?: OtherPcShare[]; items?: OtherPcItem[]; truncated?: boolean }>(
      `/api/v1/connect/pcs/${encodeURIComponent(id)}/files${where}`);
  }

  copyFromOtherPc(id: string, share: string, path: string) {
    return this.request<{ ok: boolean; name: string; size: number }>(`/api/v1/connect/pcs/${encodeURIComponent(id)}/download`, {
      method: "POST", body: JSON.stringify({ share, path }) });
  }

  sendToOtherPc(id: string, share: string, dir: string, file: File) {
    return this.request<{ ok: boolean; name: string }>(
      `/api/v1/connect/pcs/${encodeURIComponent(id)}/upload?${new URLSearchParams({ share, dir, name: file.name })}`,
      { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
  }

  otherPcClipboard(id: string, action: "take" | "send") {
    return this.request<{ ok: boolean; length: number }>(`/api/v1/connect/pcs/${encodeURIComponent(id)}/clipboard`, {
      method: "POST", body: JSON.stringify({ action }) });
  }

  /** The other PC's live screen: changed pieces (JPEG) come in and must be acknowledged once drawn; input goes out. */
  watchOtherPc(id: string, handlers: {
    onPicture: (head: PcPicture, payload: Uint8Array) => Promise<void>;
    onRefused: (why: string) => void;
    onClose: (reason: string) => void;
  }): PhoneWatch {
    const ws = this.socket(`${this.base.replace(/^http/, "ws")}/api/v1/connect/pcs/${encodeURIComponent(id)}/screen`);
    ws.binaryType = "arraybuffer";
    let chain = Promise.resolve();
    let last = "";
    ws.onopen = () => ws.send(JSON.stringify({ session: this.session }));
    ws.onmessage = (event) => {
      if (typeof event.data === "string") {
        const message = JSON.parse(event.data);
        if (message.type === "refused") handlers.onRefused(String(message.why));
        if (message.type === "closed") last = String(message.why);
        return;
      }
      const data = event.data as ArrayBuffer;
      const size = new DataView(data).getUint32(0);
      const head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, size))) as PcPicture;
      chain = chain.then(() => handlers.onPicture(head, new Uint8Array(data, 4 + size)))
        .catch(() => { if (ws.readyState === 1) ws.send("full"); })  // a piece that couldn't be drawn: ask for the whole picture
        .then(() => { if (ws.readyState === 1) ws.send("ack"); });
    };
    ws.onclose = (event) => handlers.onClose(last || event.reason);
    return {
      send: (command) => { if (ws.readyState === 1) ws.send(JSON.stringify(command)); },
      close: () => { ws.onclose = null; ws.close(); },
    };
  }

  /** The shared clipboard (Connect C7; this PC only). */
  clipboardState() {
    return this.request<ClipboardState>("/api/v1/connect/clipboard");
  }

  changeClipboard(body: Record<string, unknown>) {
    return this.request<{ ok: boolean }>("/api/v1/connect/clipboard", { method: "POST", body: JSON.stringify(body) });
  }

  /** Phone notifications (Connect C6; this PC only, memory only). */
  phoneNotifications() {
    return this.request<PhoneNotifications>("/api/v1/connect/notifications");
  }

  changePhoneNotifications(body: Record<string, unknown>) {
    return this.request<{ ok: boolean }>("/api/v1/connect/notifications", { method: "POST", body: JSON.stringify(body) });
  }

  /** Shared folders and the transfer history (Connect C5; this PC only). */
  fileShares() {
    return this.request<FileShares>("/api/v1/connect/files/shares");
  }

  changeShares(body: Record<string, unknown>) {
    return this.request<{ ok: boolean; shares: FileShare[] }>("/api/v1/connect/files/shares", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  listFiles(share: string, path: string) {
    const query = new URLSearchParams({ share, path });
    return this.request<{ items: { name: string; dir: boolean; size: number; modified: number; hidden: boolean; cloud: boolean }[] }>(
      `/api/v1/connect/files/list?${query}`,
    );
  }

  deleteFile(share: string, path: string) {
    return this.request<{ ok: boolean }>("/api/v1/connect/files/change", {
      method: "POST",
      body: JSON.stringify({ op: "delete", share, path, confirmed: true }),
    });
  }

  async uploadFile(share: string, dir: string, file: File) {
    const base = "/api/v1/connect/files/upload";
    const { id, offset: start } = await this.request<{ id: string; offset: number }>(base, {
      method: "POST",
      body: JSON.stringify({ share, dir, name: file.name, size: file.size }),
    });
    const upload = `${base}/${encodeURIComponent(id)}`;
    try {
      let offset = start;
      while (offset < file.size) {
        const end = Math.min(file.size, offset + 1024 * 1024);
        const chunk = await this.request<{ offset: number }>(`${upload}/chunk?offset=${offset}`, {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: file.slice(offset, end),
        });
        if (chunk.offset !== end) throw new Error("Unexpected upload offset.");
        offset = chunk.offset;
      }
      await this.request<{ ok: boolean }>(`${upload}/finish`, {
        method: "POST",
        body: JSON.stringify({ conflict: "rename" }),
      });
    } catch (error) {
      await this.request(`${upload}/cancel`, { method: "POST" }).catch(() => undefined);
      throw error;
    }
  }

  /** Phone access over the user's own Tailscale: this PC's address for the phone's setup, or what to set up. */
  remoteAccess() {
    return this.request<RemoteAccess>("/api/v1/connect/remote");
  }

  phoneAccessSetup() {
    return this.request<PhoneAccessJob>("/api/v1/connect/remote/setup");
  }

  changePhoneAccessSetup(stop: boolean) {
    return this.request<PhoneAccessJob>("/api/v1/connect/remote/setup",
      { method: "POST", body: JSON.stringify(stop ? { stop: true } : { confirmed: true }) });
  }

  /** Other ways to connect (guided WireGuard + DuckDNS): the state of each step. Never a key or the token. */
  altStatus() {
    return this.request<AltStatus>("/api/v1/connect/alt");
  }

  /** Save the DuckDNS name, the token (kept in Windows Credential Manager only), the updater switch, or update once now. */
  altDuckdns(body: { subdomain?: string; token?: string; updater?: boolean; update_now?: boolean }) {
    return this.request<{ ok: boolean; subdomain: string; token_stored: boolean; updater: boolean;
      update?: { ok: boolean; message: string } }>("/api/v1/connect/alt/duckdns", { method: "POST", body: JSON.stringify(body) });
  }

  altForget() {
    return this.request<{ ok: boolean }>("/api/v1/connect/alt/forget", { method: "POST", body: JSON.stringify({ confirmed: true }) });
  }

  /** New WireGuard keys; the phone's config comes back once. The caller has shown what it replaces and the user confirmed. */
  altGenerate(port?: number) {
    return this.request<AltGenerated>("/api/v1/connect/alt/wireguard", { method: "POST", body: JSON.stringify({ port, confirmed: true }) });
  }

  altCheck() {
    return this.request<AltCheck>("/api/v1/connect/alt/check", { method: "POST", body: "{}" });
  }

  /** Every address this PC can be reached at, and which one the phone app can take. */
  phoneAddresses() {
    return this.request<PhoneAddresses>("/api/v1/connect/addresses");
  }

  checkPhoneAddress(id: string) {
    return this.request<AddressCheck>("/api/v1/connect/addresses/check", { method: "POST", body: JSON.stringify({ id }) });
  }

  customPhoneAddress(action: "add" | "remove", address: string) {
    return this.request<{ ok: boolean; address: string }>("/api/v1/connect/addresses/custom", { method: "POST", body: JSON.stringify({ action, address }) });
  }

  /** The local-network connection (Connect C2; off by default). */
  lanStatus() {
    return this.request<LanStatus>("/api/v1/connect/lan");
  }

  pinAccess() {
    return this.request<PinAccess>("/api/v1/connect/pin");
  }

  setPinAccess(change: { remote_sign_in?: boolean; grants?: string[] }) {
    return this.request<PinAccess>("/api/v1/connect/pin", { method: "POST", body: JSON.stringify(change) });
  }

  /** Everyone locked out by wrong PINs may try again. */
  unlockPin() {
    return this.request<PinAccess>("/api/v1/connect/pin", { method: "POST", body: JSON.stringify({ unlock: true }) });
  }

  /** A new call PIN. It unpairs every phone and signs out every browser. */
  newPin() {
    return this.request<{ ok: boolean; pin: string }>("/api/v1/connect/pin", { method: "POST", body: JSON.stringify({ new_pin: true, confirmed: true }) });
  }

  setLan(enabled: boolean) {
    return this.request<LanStatus & { ok: boolean }>("/api/v1/connect/lan", { method: "POST", body: JSON.stringify({ enabled }) });
  }

  cancelPairing() {
    return this.request<{ ok: boolean }>("/api/v1/connect/pair/cancel", { method: "POST", body: "{}" });
  }

  updateDevice(id: string, change: { name?: string; type?: string; trusted?: boolean; preferred?: boolean; grants?: string[]; accept_key?: boolean }) {
    return this.request<{ ok: boolean; device: ConnectDevice }>(`/api/v1/connect/devices/${encodeURIComponent(id)}`, {
      method: "POST",
      body: JSON.stringify(change),
    });
  }

  /** Live status pushed by the server. Reconnects with backoff; returns a function that ends it. */
  events(onStatus: (status: Status) => void, onConnection: (connected: boolean) => void): () => void {
    let closed = false;
    let delay = 1000;
    let current: WebSocket | null = null;

    const connect = async () => {
      if (closed) return;
      try {
        if (!this.session) await this.signIn();
      } catch {
        onConnection(false);
        setTimeout(connect, (delay = Math.min(delay * 2, 15000)));
        return;
      }
      const ws = this.socket(`${this.base.replace(/^http/, "ws")}/api/v1/events`);
      current = ws;
      ws.onopen = () => ws.send(JSON.stringify({ session: this.session }));
      ws.onmessage = (event) => {
        const message = JSON.parse(String(event.data));
        if (message.type === "hello") {
          delay = 1000;
          onConnection(true);
        } else if (message.type === "status") {
          onStatus(message as Status);
        } else if (message.type === "error") {
          this.session = ""; // sign in again on the next try
        }
      };
      ws.onclose = () => {
        onConnection(false);
        if (!closed) setTimeout(connect, (delay = Math.min(delay * 2, 15000)));
      };
    };
    void connect();
    return () => {
      closed = true;
      current?.close();
    };
  }
}
