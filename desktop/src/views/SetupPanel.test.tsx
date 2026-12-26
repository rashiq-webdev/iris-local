// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { SetupState } from "../setup";
import { HUB } from "./aiHubFixture";

const pc = vi.hoisted(() => ({ state: null as unknown, runSetup: vi.fn(async () => undefined) }));
vi.mock("../setup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../setup")>()),
  setupState: async () => pc.state,
  runSetup: pc.runSetup,
}));

import { AddEngine, PartsButtons, PartsPanel, VoiceRuntime } from "./SetupPanel";

const installed: SetupState = { installed: true, other_setup: false, available: true, nvidia: false, ollama_installed: false, voice_installed: false };
beforeEach(() => { pc.state = { ...installed }; pc.runSetup.mockClear(); });
afterEach(cleanup);

async function show(element: React.ReactElement) {
  render(element);
  await act(async () => undefined);
}
async function press(name: string) {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
}

it("adds only the local AI engine where it is missing, and says when it is done", async () => {
  const done = vi.fn();
  await show(<PartsPanel part="ollama" onDone={done} />);
  expect(screen.getByRole("heading", { name: "Add the local AI engine" })).toBeTruthy();
  expect(screen.getByText(/Total: about 1\.9|Total: about 2\.0/)).toBeTruthy();
  await press("Download and add");
  expect(pc.runSetup).toHaveBeenCalledWith(expect.any(Function), { speech: false, gpu: false, ollama: true });
  expect(done).toHaveBeenCalled();
  expect(screen.getByText(/^Done\./)).toBeTruthy();
});

it("offers nothing for a part that is there, a set-up made by hand, or outside the desktop app", async () => {
  for (const state of [{ ...installed, voice_installed: true }, { ...installed, installed: false, other_setup: true }, null]) {
    pc.state = state;
    await show(<PartsPanel part="voice" otherwise={<p>Other way</p>} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("Other way")).toBeTruthy();
    cleanup();
  }
});

it("Settings, About has a button for each missing part and one that repairs without downloading anything", async () => {
  await show(<PartsButtons />);
  for (const name of ["Add the local AI engine", "Add voice", "Repair Iris"]) expect(screen.getByRole("button", { name })).toBeTruthy();
  await press("Repair Iris");   // opens the panel
  expect(screen.getByText(/Your chats, settings and AI models stay/)).toBeTruthy();
  await press("Repair Iris");   // starts it
  expect(pc.runSetup).toHaveBeenCalledWith(expect.any(Function), { speech: false, gpu: false, ollama: false });
  expect(screen.getByText(/^Done\./)).toBeTruthy();
});

it("the model step and the AI Hub say how to get the engine, also where the app can't install it", async () => {
  const hub = structuredClone(HUB);
  const again = vi.fn();
  await show(<AddEngine view={hub} onDone={again} />);
  expect(screen.queryByText(/Ollama/)).toBeNull();   // the engine is there
  cleanup();
  hub.hardware.engines.ollama.installed = false;
  await show(<AddEngine view={hub} onDone={again} />);
  expect(screen.getByRole("button", { name: "Download and add" })).toBeTruthy();
  cleanup();
  pc.state = null;
  await show(<AddEngine view={hub} onDone={again} />);
  expect(screen.getByRole("link", { name: "ollama.com/download" })).toBeTruthy();
  await press("Check again");
  expect(again).toHaveBeenCalled();
});

it("says which Microsoft part voice still needs, only where it is missing", async () => {
  await show(<VoiceRuntime />);
  expect(screen.queryByText(/One more step/)).toBeNull();   // voice isn't here at all
  cleanup();
  pc.state = { ...installed, voice_installed: true, voice_runtime: false };
  await show(<VoiceRuntime />);
  expect(screen.getByRole("button", { name: "Download from Microsoft" })).toBeTruthy();
  pc.state = { ...installed, voice_installed: true, voice_runtime: true };
  await press("Check again");
  expect(screen.queryByText(/One more step/)).toBeNull();
});
