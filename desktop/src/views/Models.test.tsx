// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import Models from "./Models";
import { BRAND } from "../branding";

afterEach(cleanup);

function renderBrains(loaded: { name: string; vram_gib?: number }[] = [], extraProviders: unknown[] = []) {
  const unloadModel = vi.fn(async () => ({ ok: true }));
  const client = {
    models: async () => ({
      installed: [{ name: "qwen3.5:9b" }],
      loaded,
      providers: [{ id: "ollama", label: "Ollama (this PC)", kind: "local", ready: true, active: true,
                    models: [{ label: "Qwen3.5 9B" }] }, ...extraProviders],
    }),
    deepBrain: async () => ({ configured: false, running: false }),
    request: async () => ({ selected: "qwen3.5:9b", options: [] }),  // the everyday-model card (ModelChoice)
    unloadModel,
  } as unknown as JarvisClient;
  render(<Models client={client} />);
  return unloadModel;
}

describe("AI Hub Brains tab", () => {
  it("lists the brains and says when nothing is loaded", async () => {
    renderBrains();
    expect(await screen.findByText(`No model is loaded. ${BRAND.assistant} loads one when it needs it.`)).toBeTruthy();
    expect(screen.getByText("Ollama (this PC)")).toBeTruthy();
    expect(screen.getByText("in use")).toBeTruthy();
    expect(await screen.findByText("Not set up")).toBeTruthy();   // Colibri
  });

  it("unloads a model that is in memory", async () => {
    const unload = renderBrains([{ name: "qwen3.5:9b", vram_gib: 5.2 }]);
    expect(await screen.findByText("5.2 GB of video memory")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Unload" }));
    await waitFor(() => expect(unload).toHaveBeenCalledWith("qwen3.5:9b"));
  });

  it("no longer offers the old hardware advice or install button (the AI Hub does that)", async () => {
    renderBrains();
    await screen.findByText("Ollama (this PC)");
    expect(screen.queryByText("Recommended for this PC")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Install / })).toBeNull();
  });

  it("lists the cloud providers added by key as cloud, with ready or no key, never as on this PC", async () => {
    renderBrains([], [
      { id: "mistral", label: "Mistral", kind: "cloud", ready: true, active: null, models: [{ label: "mistral-large-latest" }] },
      { id: "xai", label: "xAI Grok", kind: "cloud", ready: false, active: null, note: "Pay as you go: billed per token.",
        models: [{ label: "grok-4.7" }] },
      { id: "custom", label: "Custom OpenAI-compatible endpoint", kind: "cloud", ready: false, active: null, chat_only: true,
        models: [] },
    ]);
    expect(await screen.findByText("Mistral")).toBeTruthy();
    expect(screen.getByText("ready")).toBeTruthy();
    expect(screen.getAllByText("no key")).toHaveLength(2);
    expect(screen.getAllByText("cloud")).toHaveLength(3);
    expect(screen.getByText("Pay as you go: billed per token.")).toBeTruthy();
    expect(screen.getByText(`Chat only: ${BRAND.assistant} won't give it tools.`)).toBeTruthy();
    expect(screen.queryByText(/free local/i)).toBeNull();
  });
});
