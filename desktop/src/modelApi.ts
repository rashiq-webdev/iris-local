import type { IrisClient } from "./api";

const PATH = "/api/v1/models/choice";

export interface ModelChoices {
  selected: string;
  options: { name: string; vram_mb: number | null }[];
}

export function getModelChoices(client: IrisClient) {
  return client.request<ModelChoices>(PATH, { cache: "no-store" });
}

export function selectModel(client: IrisClient, model: string) {
  return client.request<{ selected: string }>(PATH, {
    method: "POST",
    body: JSON.stringify({ action: "select", model }),
  });
}

export function loadModel(client: IrisClient, model: string) {
  return client.request<{ loaded: string }>(PATH, {
    method: "POST",
    body: JSON.stringify({ action: "load", model }),
  });
}
