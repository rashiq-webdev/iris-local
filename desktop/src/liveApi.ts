import type { JarvisClient } from "./api";
import { BRAND } from "./branding";

export interface LiveSession {
  url: string;
  token: string;
}

export interface LiveApproval {
  id: string;
  summary: string;
}

export interface LiveStep {
  tool: string;
  summary: string;
}

export interface LiveStatus {
  pending: LiveApproval | null;
  busy: boolean;
  steps: LiveStep[];
}

export async function requestLiveSession(client: Pick<JarvisClient, "request">, signal: AbortSignal): Promise<LiveSession> {
  const session = await client.request<LiveSession>("/api/v1/live/session", {
    method: "POST",
    signal,
    cache: "no-store",
  });
  if (!session || typeof session.url !== "string" || !session.url.trim() ||
      typeof session.token !== "string" || !session.token.trim()) {
    throw new Error(`Cannot connect to ${BRAND.live}.`);
  }
  return session;
}

export async function requestLiveStatus(
  client: Pick<JarvisClient, "request">, room: string, signal: AbortSignal,
): Promise<LiveStatus> {
  const status = await client.request<LiveStatus>(`/api/v1/live/pending?room=${encodeURIComponent(room)}`, {
    method: "GET",
    signal,
    cache: "no-store",
  });
  if (!status || typeof status.busy !== "boolean" || !Array.isArray(status.steps) ||
      status.steps.some(step => !step || typeof step.tool !== "string" || typeof step.summary !== "string") ||
      (status.pending !== null && (!status.pending || typeof status.pending.id !== "string" ||
        !status.pending.id || typeof status.pending.summary !== "string"))) {
    throw new Error(`Cannot read ${BRAND.live} status.`);
  }
  return status;
}

export async function answerLiveApproval(
  client: Pick<JarvisClient, "request">, id: string, allow: boolean, signal: AbortSignal,
): Promise<void> {
  const result = await client.request<{ ok: boolean }>("/api/v1/approve", {
    method: "POST",
    body: JSON.stringify({ id, allow }),
    signal,
  });
  if (result?.ok !== true) throw new Error("Cannot send your answer.");
}
