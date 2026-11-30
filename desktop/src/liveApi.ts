import type { JarvisClient } from "./api";

export interface LiveSession {
  url: string;
  token: string;
}

export async function requestLiveSession(client: Pick<JarvisClient, "request">, signal: AbortSignal): Promise<LiveSession> {
  const session = await client.request<LiveSession>("/api/v1/live/session", {
    method: "POST",
    signal,
    cache: "no-store",
  });
  if (!session || typeof session.url !== "string" || !session.url.trim() ||
      typeof session.token !== "string" || !session.token.trim()) {
    throw new Error("Cannot connect to Jarvis Live.");
  }
  return session;
}
