// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { JarvisClient } from "../api";
import type { HardwareAdvice, InstallStatus } from "../types";
import Models from "./Models";

afterEach(cleanup);

const advice: HardwareAdvice = {
  hardware: {
    ram_gb: 32,
    cpu: "Test CPU",
    cores: 8,
    gpu: "Test GPU",
    vram_gb: 8,
    driver: null,
  },
  tier: "performance",
  model: "qwen3.5:9b",
  profile: "balanced",
  speech: "gpu",
  why: "The model fits on this GPU.",
  differs: [],
};

const idle: InstallStatus = { model: null, running: false, status: "idle", completed: 0, total: 0, error: null };

function renderModels(recommendation: HardwareAdvice | null, install: InstallStatus = idle) {
  const client = {
    models: async () => ({
      installed: [{ name: "qwen3.5:4b" }],
      loaded: [],
      recommendation,
    }),
    deepBrain: async () => ({ configured: false, running: false }),
    request: async () => ({ selected: "qwen3.5:9b", options: [] }),  // the everyday-model card (ModelChoice)
    installStatus: async () => install,
  } as unknown as JarvisClient;
  render(<Models client={client} />);
}

describe("hardware recommendation", () => {
  it("shows the GPU, model, and install hint for a missing model", async () => {
    renderModels(advice);
    expect(await screen.findByText("Test GPU (8 GB) · 32 GB RAM, 8 cores")).toBeTruthy();
    expect(screen.getByText("qwen3.5:9b")).toBeTruthy();
    expect(screen.getByText("Not installed yet.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Install qwen3.5:9b" })).toBeTruthy();
  });

  it("shows differences from the current settings", async () => {
    const difference = "profile is eco; balanced suits this PC";
    renderModels({ ...advice, differs: [difference] });
    expect(await screen.findByText("Your settings differ:")).toBeTruthy();
    expect(screen.getByText(difference)).toBeTruthy();
  });

  it("shows the hardware check fallback after models load", async () => {
    renderModels(null);
    await waitFor(() => expect(screen.getByText("qwen3.5:4b")).toBeTruthy());
    expect(screen.getByText("Couldn't check this PC's hardware.")).toBeTruthy();
  });

  it("shows a running download's progress instead of the button", async () => {
    renderModels(advice, { model: "qwen3.5:9b", running: true, status: "pulling", completed: 50, total: 200, error: null });
    expect(await screen.findByText("Downloading qwen3.5:9b… 25%")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Install qwen3.5:9b" })).toBeNull();
  });
});
