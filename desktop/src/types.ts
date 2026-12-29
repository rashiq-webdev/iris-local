// Shapes returned by /api/v1 (only the fields the app reads).

export interface UpdateCheck {
  current: string;
  /** False (or missing, from an older server): this copy can't say which beta it is. */
  known?: boolean;
  latest: string | null;
  /** Null: it can't be told whether `latest` is newer than this copy. */
  newer: boolean | null;
  url: string | null;
  assets: { name: string; size: number; sha256: string; url: string }[];
}

export interface Step {
  [key: string]: unknown;
}

export interface ClaudeSession {
  session: string;
  session_id: string;
  name?: string;
  project?: string;
  state: string;
  folder?: string;
  needs?: string;
  tool?: string;
  detail?: string;
  seconds_ago?: number | null;
  can_continue?: boolean;
}

export interface CodexSession {
  session: string;
  project?: string;
  account?: string;
  state: string;
  request?: string;
  step?: string;
  last_message?: string;
  needs?: string;
  seconds_ago?: number;
}

export interface AgentOption {
  id: string;
  label: string;
}

export interface AgentQuestion {
  question: string;
  header?: string;
  multiSelect?: boolean;
  options?: { label: string; description?: string }[];
}

export interface AgentPrompt {
  id: string;
  agent?: string;
  project?: string;
  tool?: string;
  action?: string;
  kind: "permission" | "question" | "plan" | string;
  options: AgentOption[];
  questions?: AgentQuestion[];
  plan?: string;
}

export interface DevProcess {
  name: string;
  running: boolean;
  command: string;
  cwd: string;
}

export interface Gpu {
  name: string;
  temperature_c: string;
  vram_used_mib: string;
  vram_total_mib: string;
  utilization_percent: string;
}

export interface SystemOverview {
  cpu_percent?: number;
  ram_used_gib?: number;
  ram_total_gib?: number;
  ram_percent?: number;
  disks?: { drive: string; free_gib: number; total_gib: number; used_percent: number }[];
  gpu?: Gpu[];
  uptime_hours?: number;
  error?: string;
}

export interface Status {
  busy: boolean;
  request: string;
  stage?: string;
  steps: Step[];
  last_reply?: string;
  pending: { id: string; summary: string } | null;
  paused: boolean;
  mode: string;
  locked?: boolean;
  microphone_muted?: boolean;
  claude_code?: ClaudeSession[];
  claude_approvals?: AgentPrompt[];
  codex?: CodexSession[];
  cloud?: { on: boolean; label?: string; vendor?: string };
  local_only_mode?: boolean;
  pc?: { system?: SystemOverview; active_window?: { title: string; app: string } | null } | null;
  build?: string;
}

export interface Task {
  id: string;
  kind: string;
  title?: string;
  channel?: string;
  state: "queued" | "running" | "waiting_approval" | "done" | "failed" | "cancelled" | string;
  attempts: number;
  max_attempts?: number;
  next_run?: number;
  created: number;
  updated: number;
  result?: unknown;
  error?: string | null;
  cancel_requested?: number;
  approval?: { id: string; summary: string } | null;
}

export interface TaskEvent {
  id: number;
  time: number;
  kind: string;
  data: string | Record<string, unknown>;
}

export interface TurnResult {
  heard?: string;
  reply: string;
  tools?: string[]; // "web_search ok", "android_call denied/failed"
  brain?: { label?: string; brain?: string } | Record<string, unknown>;
  seconds?: number;
  audio?: string | null;
  more_audio?: string | null;
  ignored?: string;
  note?: string;
  error?: string;
  loudness?: number;
  speech_seconds?: number;
  task?: string; // the multi-step task this request was started as (its card shows the steps live)
}

export type ChatStreamEvent =
  | { type: "text"; text: string }
  | { type: "reset" }
  | ({ type: "done" } & TurnResult)
  | { type: "error"; error: string };

/** A chat kept on this PC (Chat > History). */
export interface ChatSessionSummary {
  id: string;
  title: string;
  updated: string;
  created: string;
  count: number;
  channel: string;
}

export interface ChatSessionMessage {
  from: "you" | "jarvis" | "note";
  text: string;
  time: string;
  spoken?: boolean;
  tools?: string[];
  brain?: string;
  seconds?: number;
  task?: string;
}

export interface ChatSession extends ChatSessionSummary {
  messages: ChatSessionMessage[];
}

/** A spoken answer to an approval: "yes"/"no" when it decided, otherwise why not (unclear, not_your_voice, ...). */
export interface VoiceAnswer {
  answer: "yes" | "no" | null;
  why: string;
  heard: string;
  note: string;
}

export interface Device {
  id: string;
  name: string;
  created: string;
  expires: string;
  last_seen?: string;
}

/** The optional Colibri deep brain (Models page). */
export interface DeepBrainStatus {
  configured: boolean;
  running: boolean;
  model: string;
  url: string;
  vram_gb: number;
  note: string;
}

export interface ModelInfo {
  installed: { name: string; size_gib?: number; parameters?: string; quantization?: string; approved?: boolean }[];
  loaded: { name: string; vram_gib?: number; expires?: string }[];
  free_vram_mb?: number | null;
  error?: string;
  providers?: { id: string; label: string; kind: string; ready: boolean; active?: boolean | null; note?: string; chat_only?: boolean; models: { id: string; label: string }[] }[];
  recommendation?: HardwareAdvice | null;
}

export interface InstallStatus {
  model: string | null;
  running: boolean;
  status: string;
  completed: number;
  total: number;
  error: string | null;
}

export interface KeysStatus {
  /** Server-driven: every key slot the PC offers (new providers appear without an app change). */
  keys: {
    name: string;
    label: string;
    stored: boolean;
    /** A plain-words pricing note, only where the provider's own docs say so. */
    note?: string;
  }[];
  claude_endpoint: string;
  /** The user's own https OpenAI-compatible endpoint (not a secret; its key is the "custom" slot). */
  custom_endpoint?: { base_url: string; model: string; tools: boolean };
}

export interface HardwareAdvice {
  hardware: {
    ram_gb: number | null;
    cpu: string | null;
    cores: number | null;
    gpu: string | null;
    vram_gb: number | null;
    driver: string | null;
  };
  tier: string;
  model: string;
  profile: string;
  speech: string;
  why: string;
  differs: string[];
}

export interface Note {
  id: number;
  text: string;
  created: string;
}

export interface MemoryOverview {
  status: { notes: number; folders: number; files: number; chunks: number; with_vectors: number; embed_model: string };
  notes: Note[];
  folders: { id: number; path: string; added: string; files: number }[];
}

export interface MemoryHit {
  kind: "note" | "document";
  id: number;
  text: string;
  where: string;
}

export interface BrainOption {
  id: string;
  label: string;
  vendor?: string;
  /** OpenAI-compatible providers added by key: the models to choose from and the one in use. */
  models?: string[];
  model?: string;
  /** Any "vendor/model" id may be typed (OpenRouter). */
  any_model?: boolean;
  chat_only?: boolean;
  note?: string;
}

export interface SecurityReport {
  mode: string;
  /** Strict local-only mode (nothing goes to a cloud AI or speech service). */
  local_only_mode?: boolean;
  modes: string[];
  grants: string[];
  grantable: string[];
  approved_roots: string[];
  paused: boolean;
  cloud: { on: boolean; label?: string; vendor?: string; current?: string; options?: BrainOption[]; scope: string; consent_since?: string | null };
  voice_lock: { enrolled: boolean; lock: boolean; clips: number };
  auto_sign_in: boolean;
  devices: number;
  skills: Record<string, { version?: string; highest_risk?: string; approved?: string }>;
  mcp_servers: Record<string, { tools: Record<string, string>; approved: string }>;
  wake_word: boolean;
  audit: { time: string; kind: string; outcome: string; details: unknown }[];
}

export interface Reminder {
  id: number;
  due: string;
  message: string;
  delivered: boolean;
  repeat: string;
  paused: boolean;
}

export interface Watch {
  id: number;
  kind: string;
  threshold: number;
  target: string;
}

export interface RemindersOverview {
  reminders: Reminder[];
  watches: Watch[];
  notifications: { at: string; source: string; message: string }[];
}

/** Privacy Mode (Connect C4): the PC's physical screens dark while a paired device works on the virtual monitor. */
export interface PrivacyStatus {
  supported: boolean;
  why: string;
  on: boolean;
  since: string;
  device: string;
  ended: string;
  end_reason: string;
}

export interface ConnectDevice {
  id: string;
  name: string;
  type: "phone" | "tablet" | "pc" | string;
  created: string;
  expires: string;
  last_seen?: string;
  trusted: boolean;
  /** It got its key with only the call PIN and is not trusted yet: it can refuse a waiting action but not approve it. */
  by_pin?: boolean;
  preferred: boolean;
  grants: string[];
  status?: { battery?: number; charging?: boolean; os?: string; model?: string; app_version?: string; network?: string; at?: string };
  /** Connect C2: the device's pinned key (or one it offered, waiting for the owner). */
  identity?: { state: "pinned" | "offered" | "none"; fingerprint: string };
  online?: boolean;
  transport?: "tailscale" | "lan" | "local" | "";
}

/** Phone access over the user's own Tailscale (read-only status). */
/** The one-button phone access set-up (GET/POST /api/v1/connect/remote/setup). */
export interface PhoneAccessJob {
  running: boolean;
  step: "" | "install" | "sign_in" | "publish" | "check";
  message: string;
  link: string;
  error: string;
  done: boolean;
}

export interface RemoteAccess {
  installed: boolean;
  running: boolean;
  certificates: boolean;
  serving: boolean;
  address: string;
  next: string[];
  error?: string;
  /** Only this Tailscale login gets in, and it is not the one this PC uses now: the owner's phone is refused. */
  other_login?: string;
  /** Published, but no login was chosen yet: every account on the tailnet reaches the sign-in page (absent from an older server). */
  open_to_tailnet?: boolean;
  /** Where a new phone gets the app, and that address as a QR code (absent from an older server). */
  app_page?: string;
  app_qr_svg?: string;
}

export type CheckState = "ok" | "warn" | "fail" | "unknown";

/** Other ways to connect: the guided WireGuard + DuckDNS setup (GET /api/v1/connect/alt). No keys or token are ever in it. */
export interface AltStatus {
  methods: { id: "tailscale" | "wireguard"; label: string; recommended: boolean; summary: string; ready: boolean }[];
  duckdns: { subdomain: string; endpoint: string; token_stored: boolean; updater: boolean;
    last_update: { at: string; ok: boolean; error: string } | null };
  wireguard: { installed: boolean; generated: boolean; tunnel: string; conf_path: string; service: "running" | "stopped" | "missing";
    port: number; generated_at: string };
  router: { lan_ip: string; port: number; protocol: string; text: string };
  iris_app: { vpn_listener_running: boolean; vpn_domain: string };
  certificate?: CertificateStatus | null;
}

export interface CertificateStatus {
  domain: string; present: boolean; expires: string; days_left: number | null; due: boolean; problem: string;
  renew_days: number; token_stored: boolean; lego_found: boolean;
  last: { at: string; ok: boolean; code: string; message: string } | null;
}

export interface AltCheckRow { id: string; label: string; state: CheckState; detail: string; fix: string }
export interface AltCheck { checked_at: string; name: string; public_ip: string; rows: AltCheckRow[]; verified: string[]; not_verified: string[] }
export interface AltGenerated { ok: boolean; phone_config: string; qr_svg: string; server_conf_path: string; tunnel: string; port: number; note: string }

export interface PhoneAddress {
  id: string;
  kind: string;
  label: string;
  address: string;
  available: boolean;
  phone_entry: "yes" | "after_pairing" | "no";
  /** Whether the phone can pair at this address: "check" for a custom address until Check has run. */
  pair_here: "yes" | "no" | "check";
  /** How the phone trusts the certificate there: a normal one, or this PC's own (pinned by fingerprint). */
  pair_mode: "ca" | "pinned" | "";
  fingerprint: string;
  check_code: string;
  why: string;
  qr_svg: string;
  custom?: boolean;
}
export interface PhoneAddresses { addresses: PhoneAddress[]; notes: string[] }
export interface AddressCheck {
  id: string;
  state: CheckState;
  detail: string;
  pair_here?: PhoneAddress["pair_here"];
  pair_mode?: PhoneAddress["pair_mode"];
  fingerprint?: string;
  check_code?: string;
  qr_svg?: string;
}

/** Signing in with the call PIN from another device (GET/POST /api/v1/connect/pin). */
export interface PinAccess {
  remote_sign_in: boolean;
  grants: string[];
  choices: Record<string, string>;
  suggest_off: boolean;
  /** The call PIN is an old one with fewer than 8 digits. */
  short_pin?: boolean;
  /** Who must wait after too many wrong PINs; until is null when only the owner can end it. */
  locked?: { who: string; until: number | null }[];
}

export interface LanStatus {
  enabled: boolean;
  running: boolean;
  port: number;
  addresses: string[];
  fingerprint: string;
  discovery: boolean;
  error: string;
}

export interface FileShare {
  id: string;
  path: string;
  name: string;
  write: boolean;
  inbox: boolean;
  available: boolean;
}

export interface FileShares {
  shares: FileShare[];
  history: { time: string; kind: string; share: string; path: string; size: number; device: string; outcome: string }[];
}

export interface CallsOverview {
  devices: Record<string, { call: { state: "ringing" | "offhook" | "idle"; at: number }; last?: { command: string; result: string; at: number } | null }>;
}

export interface PhoneNotification {
  reply?: boolean;
  key: string;
  package: string;
  app: string;
  title: string;
  text: string;
  hidden: boolean;
  time: number;
}

export interface PhoneNotifications {
  devices: { id: string; name: string; items: PhoneNotification[] }[];
  muted: string[];
  toast: boolean;
}

export interface ClipboardState {
  auto: string[];
  history: { time: number; direction: string; device: string; held: string; text: string; length: number }[];
}

export interface MirrorStream {
  device: string;
  name: string;
  since: number;
  frames: number;
  width: number;
  height: number;
  codec: string;
  control: boolean;
  watched: boolean;
}

export interface PairingStart {
  ok: boolean;
  code: string;
  expires_in: number;
  qr_svg: string;
  link: string;
  /** The QR code only gives the phone this PC's address: the 6 digits are typed after scanning it. */
  qr_needs_code?: boolean;
  /** False: neither phone access nor the home-network connection is on, so a new phone has no way to this PC. */
  reachable?: boolean;
  /** This PC's Tailscale address, to type in the app when scanning doesn't work. */
  address?: string;
  /** For a phone that was paired before and still has the address: a code with the secret only. */
  again_qr_svg?: string;
  /** What the phone shows to compare when the code is typed at the home-network address ("" when that listener is off). */
  check_code?: string;
}

export interface ConnectDevices {
  devices: ConnectDevice[];
  capabilities: Record<string, string>;
  max: number;
  types: string[];
}

/** Another PC with Iris that this PC is paired with (Iris Connect, PC to PC). */
export interface OtherPc {
  id: string;
  name: string;
  added: string;
  addresses: string[];
}

export interface OtherPcInfo extends OtherPc {
  online: true;
  way: "home" | "tailscale";
  ms: number;
  /** What the other PC's owner allows this PC to do there. */
  grants: string[];
}

export interface OtherPcLook {
  address: string;
  /** True at a home address: the owner compares check_code with the other PC's screen. */
  compare: boolean;
  fingerprint: string;
  check_code: string;
}

export interface OtherPcShare { id: string; name: string; write: boolean; available?: boolean }
export interface OtherPcItem { name: string; dir: boolean; size: number; hidden?: boolean; cloud?: boolean }
