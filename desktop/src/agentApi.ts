import type { JarvisClient } from "./api";

/** The AI workspace (jarvis_server/agent_api.py, /api/v1/agent/). Plans and actions only: the server never sends model reasoning. */
export type StepStatus = "pending" | "running" | "done" | "failed" | "blocked" | "skipped";

/** One word for a whole task: the engine state, "paused", or how a finished run ended. */
export type AgentStatus =
  | "queued" | "running" | "waiting_approval" | "paused" | "done" | "cancelled" | "failed" | "blocked" | "stopped" | "incomplete";

export interface AgentOff { enabled: false; message: string }

export interface AgentState { enabled: boolean; wired: boolean; message?: string }

export interface AgentSummary {
  id: string;
  title: string;
  state: string;
  status: AgentStatus;
  paused: boolean;
  cancel_requested: boolean;
  created: number;
  updated: number;
  attempts: number;
  progress: number;
  steps_total: number;
  steps_done: number;
  current: string;
  plan_summary: string;
  error: string;
  approval: { id: string; summary: string } | null;
}

export interface AgentStep { id: string; title: string; status: StepStatus; depends_on: string[]; attempts: number; note: string }

export interface AgentEvent { id: number; time: number; kind: string; data: Record<string, unknown> }

export interface AgentFinal {
  status: "completed" | "blocked" | "stopped" | "incomplete";
  completed: string[];
  unresolved: { step: string; title: string; why: string; status: string }[];
  reason?: string;
  contradiction?: boolean;
}

export interface AgentDetail extends AgentSummary {
  prompt: string;
  plan: { goal: string; revision: number; steps: AgentStep[] } | null;
  budget: {
    actions: number; tokens: number; retries: number; elapsed: number;
    limits: { actions?: number; wall_seconds?: number; tokens?: number; retries?: number };
  };
  final: AgentFinal | null;
  answer?: string;
  artifacts: { path: string; tool: string }[];
  events: AgentEvent[];
  cursor: number;
  wired: boolean;
}

export interface BrainProfile { name: string; purpose: string; model: string; valid: boolean; problem: string | null; experimental: boolean }
export interface BrainChoice { active: string; profiles: BrainProfile[]; installed_known: boolean }

export type Listing = { enabled: true; tasks: AgentSummary[] } | AgentOff;

type Api = Pick<JarvisClient, "request">;
const BASE = "/api/v1/agent";
const post = <T,>(client: Api, path: string, body: Record<string, unknown> = {}) =>
  client.request<T>(`${BASE}${path}`, { method: "POST", body: JSON.stringify(body) });
const id = (task: string) => `/tasks/${encodeURIComponent(task)}`;

export const agentState = (client: Api) => client.request<AgentState>(`${BASE}/status`, { cache: "no-store" });
export const setAgentEnabled = (client: Api, on: boolean) => post<{ enabled: boolean; wired: boolean }>(client, "/enabled", { on });

export interface HistoryFilter { state?: string; q?: string; limit?: number }
export function agentTasks(client: Api, filter: HistoryFilter = {}, history = false): Promise<Listing> {
  const query = new URLSearchParams();
  if (filter.state) query.set("state", filter.state);
  if (filter.q) query.set("q", filter.q);
  if (filter.limit) query.set("limit", String(filter.limit));
  const text = query.toString();
  return client.request<Listing>(`${BASE}/${history ? "history" : "tasks"}${text ? `?${text}` : ""}`, { cache: "no-store" });
}

export const agentTask = (client: Api, task: string) =>
  client.request<{ enabled: true; task: AgentDetail } | AgentOff>(`${BASE}${id(task)}`, { cache: "no-store" });
export const agentEvents = (client: Api, task: string, after: number) =>
  client.request<{ enabled: true; events: AgentEvent[]; cursor: number; state: string; status: AgentStatus } | AgentOff>(
    `${BASE}${id(task)}/events?after=${after}`, { cache: "no-store" });

export const pauseAgentTask = (client: Api, task: string) => post<{ ok: boolean }>(client, `${id(task)}/pause`);
export const resumeAgentTask = (client: Api, task: string) => post<{ ok: boolean; wired: boolean }>(client, `${id(task)}/resume`);
export const stopAgentTask = (client: Api, task: string) => post<{ ok: boolean }>(client, `${id(task)}/stop`);
export const retryAgentTask = (client: Api, task: string) =>
  post<{ ok: boolean; task_id: string; existing: boolean }>(client, `${id(task)}/retry`);
export const answerAgentApproval = (client: Api, task: string, approval: string, allow: boolean) =>
  post<{ ok: boolean; allowed: boolean }>(client, `${id(task)}/answer`, { approval_id: approval, allow });

export const agentBrain = (client: Api) => client.request<(BrainChoice & { enabled: true }) | AgentOff>(`${BASE}/brain`, { cache: "no-store" });
export const chooseAgentBrain = (client: Api, profile: string) => post<BrainChoice>(client, "/brain", { profile });
