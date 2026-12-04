import type { JarvisClient } from "./api";

type Client = Pick<JarvisClient, "request">;

export type ProfileName = "reflex" | "lite" | "voice" | "balanced" | "coding" | "deep" | "community" | "custom";

export interface BrainProfile {
  name: ProfileName;
  model: string | null;
  effective_model: string | null;
  num_ctx: number | null;
  max_tokens: number | null;
  think: boolean;
  keep_alive: string;
  purpose: string;
  valid: boolean;
  problem: string | null;
  experimental: boolean;
  chat_only_by_default: boolean;
}

export interface BrainsView {
  profiles: Record<ProfileName, BrainProfile>;
  active: ProfileName | "auto";
  auto: { profile: ProfileName; model: string | null; reason: string };
  installed: string[];
  ollama_ok: boolean;
  context_choices: number[];
  max_tokens_range: [number, number];
  keep_alive_choices: string[];
}

export type ProfileConfig = Partial<Pick<BrainProfile, "model" | "num_ctx" | "max_tokens" | "think" | "keep_alive">>;

const path = "/api/v1/ai-hub/brains";

function checked(view: BrainsView): BrainsView {
  if (!view || typeof view !== "object" || !view.profiles || typeof view.profiles !== "object" || !view.auto ||
      !Array.isArray(view.installed)) {
    throw new Error("Cannot read brain profiles.");
  }
  return view;
}

export async function getBrains(client: Client, signal?: AbortSignal) {
  return checked(await client.request<BrainsView>(path, { method: "GET", cache: "no-store", signal }));
}

async function change(client: Client, body: object) {
  const view = await client.request<BrainsView & { error?: string }>(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (view && "error" in view && view.error) throw new Error(view.error);
  return checked(view);
}

export const setProfile = (client: Client, profile: ProfileName, config: ProfileConfig) =>
  change(client, { action: "set", profile, config });
export const activateProfile = (client: Client, profile: ProfileName | "auto") =>
  change(client, { action: "activate", profile });
export const resetProfile = (client: Client, profile: ProfileName) => change(client, { action: "reset", profile });
