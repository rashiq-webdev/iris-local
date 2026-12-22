// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { BrainsView, ProfileName } from "../brainProfiles";
import BrainProfiles from "./BrainProfiles";

afterEach(cleanup);

const NAMES: ProfileName[] = ["reflex", "lite", "voice", "balanced", "coding", "deep", "community", "custom"];

function makeView(overrides: Partial<BrainsView> = {}): BrainsView {
  const profiles = Object.fromEntries(NAMES.map((name) => [name, {
    name, model: null, effective_model: name === "reflex" ? null : "qwen3.5:9b", num_ctx: null, max_tokens: null,
    think: false, keep_alive: "", purpose: `Purpose of ${name}.`, valid: true, problem: null,
    experimental: name === "community" || name === "custom", chat_only_by_default: name === "community" || name === "custom",
  }])) as unknown as BrainsView["profiles"];
  return {
    profiles, active: "auto", auto: { profile: "balanced", model: "qwen3.5:9b", reason: "A normal request." },
    installed: ["qwen3.5:9b", "qwen3.5:2b"], ollama_ok: true, context_choices: [2048, 4096, 8192],
    max_tokens_range: [64, 8192], keep_alive_choices: ["", "10m"], ...overrides,
  };
}

function setup(first: BrainsView | Error, after?: BrainsView | Error) {
  const request = vi.fn(async (_path: string, init?: RequestInit) => {
    const next = init?.method === "POST" ? after : first;
    if (next instanceof Error) throw next;
    return next;
  });
  render(<BrainProfiles client={{ request } as unknown as JarvisClient} />);
  return request;
}

describe("Brain profiles", () => {
  it("renders a card per profile and explains what Auto chooses", async () => {
    setup(makeView());
    for (const title of ["Reflex", "Lite", "Voice", "Balanced", "Coding", "Deep", "Community", "Custom"]) {
      expect(await screen.findByRole("article", { name: `${title} profile` })).toBeTruthy();
    }
    expect(screen.getByText(/Auto chooses qwen3.5:9b \(Balanced\) right now because/)).toBeTruthy();
    expect(screen.getByText("Purpose of coding.")).toBeTruthy();
  });

  it("offers only installed models in the picker", async () => {
    setup(makeView());
    const card = await screen.findByRole("article", { name: "Lite profile" });
    const options = within(card).getAllByRole("option").map((option) => option.textContent);
    expect(options).toContain("qwen3.5:2b");
    expect(options).not.toContain("qwen3.5:27b");
  });

  it("marks Community and Custom experimental and chat-only", async () => {
    setup(makeView());
    for (const title of ["Community", "Custom"]) {
      const card = await screen.findByRole("article", { name: `${title} profile` });
      expect(within(card).getByText("Experimental")).toBeTruthy();
      expect(within(card).getByText("Chat-only")).toBeTruthy();
    }
    expect(within(screen.getByRole("article", { name: "Lite profile" })).queryByText("Experimental")).toBeNull();
  });

  it("edits and saves a profile", async () => {
    const request = setup(makeView(), makeView());
    const card = await screen.findByRole("article", { name: "Lite profile" });
    // The model list can arrive after the card renders (it flaked on a slow CI machine): wait for the option first.
    await waitFor(() => expect(within(card).getByLabelText("Model").querySelector('option[value="qwen3.5:2b"]')).toBeTruthy());
    fireEvent.change(within(card).getByLabelText("Model"), { target: { value: "qwen3.5:2b" } });
    fireEvent.change(within(card).getByLabelText("Context"), { target: { value: "2048" } });
    fireEvent.change(within(card).getByLabelText("Answer length"), { target: { value: "300" } });
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("/api/v1/ai-hub/brains", expect.objectContaining({ method: "POST" })));
    const body = JSON.parse(request.mock.calls.find(([, init]) => init?.method === "POST")![1]!.body as string);
    expect(body).toEqual({ action: "set", profile: "lite",
      config: { model: "qwen3.5:2b", num_ctx: 2048, max_tokens: 300, think: false } });
  });

  it("activates a profile and shows it as active", async () => {
    setup(makeView(), makeView({ active: "coding" }));
    const card = await screen.findByRole("article", { name: "Coding profile" });
    fireEvent.click(within(card).getByRole("button", { name: "Activate" }));
    expect(await within(card).findByText("Active")).toBeTruthy();
  });

  it("resets a profile", async () => {
    const request = setup(makeView(), makeView());
    const card = await screen.findByRole("article", { name: "Voice profile" });
    fireEvent.click(within(card).getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(request.mock.calls.some(([, init]) => init?.body === JSON.stringify({ action: "reset", profile: "voice" }))).toBe(true));
  });

  it("shows the server's plain sentence when a change is refused", async () => {
    setup(makeView(), new Error("Install this model before using it."));
    const card = await screen.findByRole("article", { name: "Lite profile" });
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Install this model before using it.");
  });

  it("shows an error when the profiles cannot be read", async () => {
    setup(new Error("Sign in again."));
    expect((await screen.findByRole("alert")).textContent).toBe("Sign in again.");
  });

  it("shows a profile's problem and the Reflex card has no model controls", async () => {
    const view = makeView();
    view.profiles.community = { ...view.profiles.community, valid: false, problem: "Pick a model for this profile first." };
    setup(view);
    expect(await screen.findByText("Pick a model for this profile first.")).toBeTruthy();
    const reflex = screen.getByRole("article", { name: "Reflex profile" });
    expect(within(reflex).queryByLabelText("Model")).toBeNull();
    expect(within(reflex).getByText(/No language model/)).toBeTruthy();
  });
});
