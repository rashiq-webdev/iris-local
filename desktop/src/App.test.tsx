// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// A stand-in JarvisClient: health and sign-in succeed, the event feed reports `status`, and every other call stays
// pending (each view then shows its loading state), so only the shell's own behaviour is under test.
const status = {
  busy: false, steps: [], pending: null as null | { id: string; summary: string },
  claude_approvals: [] as unknown[],
};
const link = { connected: true };

vi.mock("./api", () => {
  class ApiError extends Error {}
  class JarvisClient {
    constructor() {
      return new Proxy(this, {
        get(_target, name) {
          if (name === "health") return async () => ({ ok: true, build: "test" });
          if (name === "signIn") return async () => undefined;
          if (name === "events") return (onStatus: (s: unknown) => void, onConnected: (c: boolean) => void) => {
            onStatus(status);
            onConnected(link.connected);
            return () => undefined;
          };
          if (name === "then") return undefined;
          return () => new Promise(() => undefined);
        },
      });
    }
  }
  return { ApiError, JarvisClient };
});

const live = { flags: { setup_live: false }, request: null as null | (() => void) };
vi.mock("./liveSetup", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./liveSetup")>()),
  launchFlags: async () => ({ ...live.flags }),
  onSetupLiveRequest: (callback: () => void) => {
    live.request = callback;
    return () => { live.request = null; };
  },
}));

import App, { LIVE_STEP_DONE, MODEL_STEP_DONE } from "./App";
import { BRAND } from "./branding";

async function start() {
  render(<App />);
  await act(async () => undefined);
  await act(async () => undefined);
}

function go(label: string) {
  fireEvent.click(screen.getByRole("button", { name: label }));
}

describe("the app shell", () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = () => undefined;  // not in jsdom
    window.localStorage.clear();
    window.localStorage.setItem(MODEL_STEP_DONE, "done");  // first-run model step: see its own test
    status.pending = null;
    status.claude_approvals = [];
    link.connected = true;
    live.flags = { setup_live: false };
    live.request = null;
  });
  afterEach(() => cleanup());

  it("opens every section", async () => {
    await start();
    for (const label of ["Overview", "Chat", "AI Hub", "Tasks", "Developer", "Memory", "My devices", "Files",
      "Notifications", "Companion", "Phone screen", "Security", "Settings"]) {
      go(label);
      await act(async () => undefined);
      expect(screen.getByRole("button", { name: label }).getAttribute("aria-current")).toBe("page");
    }
  });

  it("keeps the chat (and a Live call in it) alive while other sections are open", async () => {
    await start();
    go("Chat");
    const box = screen.getByPlaceholderText(new RegExp(`Message ${BRAND.assistant}`)) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "half-typed request" } });
    go("Overview");
    await act(async () => undefined);
    go("Chat");
    expect((screen.getByPlaceholderText(new RegExp(`Message ${BRAND.assistant}`)) as HTMLTextAreaElement).value).toBe("half-typed request");
  });

  it("shows waiting approvals and agent questions and leads to them", async () => {
    status.pending = { id: "a1", summary: "Close Notepad" };
    status.claude_approvals = [{ id: "c1", kind: "permission", agent: "claude", action: "Run tests", options: [] }];
    await start();
    go("Chat");
    go("Approval waiting");
    expect(screen.getByRole("button", { name: "Overview" }).getAttribute("aria-current")).toBe("page");
    go("Coding agent asking");
    expect(screen.getByRole("button", { name: "Developer" }).getAttribute("aria-current")).toBe("page");
  });

  it("Ctrl+K finds a section by name or by what it does", async () => {
    await start();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await act(async () => undefined);
    const box = screen.getByRole("textbox", { name: "Search sections and actions" });
    fireEvent.change(box, { target: { value: "clipboard" } });  // a keyword of Notifications
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: "Notifications" }).getAttribute("aria-current")).toBe("page");
  });

  it("groups collapse (never the open section's) and favourites pin to the top", async () => {
    await start();
    const connect = screen.getByRole("button", { name: /^Connect/ });
    fireEvent.click(connect);
    expect(screen.queryByRole("button", { name: "Files" })).toBeNull();
    expect(connect.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(connect);
    fireEvent.click(screen.getByRole("button", { name: "Pin Files to favourites" }));
    expect(screen.getByRole("group", { name: "Favourites" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Files" })).toHaveLength(2);
  });

  it(`says plainly when the connection to ${BRAND.assistant} is lost`, async () => {
    link.connected = false;
    await start();
    expect(screen.getByRole("alert").textContent).toContain(`Lost the connection to ${BRAND.assistant}`);
    expect(screen.getByRole("status").textContent).toContain("Reconnecting");
  });

  it("asks for an AI model once on first run, and Skip never waits for the network", async () => {
    window.localStorage.removeItem(MODEL_STEP_DONE);
    await start();
    expect(screen.getByRole("heading", { name: "Choose your AI model" })).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain("Checking this PC");
    go("Skip for now");
    expect(window.localStorage.getItem(MODEL_STEP_DONE)).toBe("done");
    // Then the optional Jarvis Live step, which Skip also ends.
    expect(screen.getByRole("heading", { name: new RegExp(BRAND.live) })).toBeTruthy();
    go("Skip for now");
    expect(screen.getByRole("button", { name: "Overview" }).getAttribute("aria-current")).toBe("page");
    expect(window.localStorage.getItem(LIVE_STEP_DONE)).toBe("done");
    cleanup();
    await start();
    expect(screen.queryByRole("heading", { name: "Choose your AI model" })).toBeNull();
    expect(screen.queryByRole("heading", { name: new RegExp(BRAND.live) })).toBeNull();
  });

  it(`does not show the ${BRAND.live} step to someone who already finished the first run`, async () => {
    await start();
    expect(screen.queryByRole("heading", { name: new RegExp(BRAND.live) })).toBeNull();
  });

  it(`opens the ${BRAND.live} step when the installer's --setup-live flag is set`, async () => {
    live.flags = { setup_live: true };
    await start();
    expect(screen.getByRole("heading", { name: new RegExp(BRAND.live) })).toBeTruthy();
    go("Skip for now");
    expect(screen.getByRole("button", { name: "Overview" }).getAttribute("aria-current")).toBe("page");
  });

  it(`opens the ${BRAND.live} step when the app is launched again with --setup-live`, async () => {
    await start();
    expect(screen.queryByRole("heading", { name: new RegExp(BRAND.live) })).toBeNull();
    await act(async () => live.request?.());
    expect(screen.getByRole("heading", { name: new RegExp(BRAND.live) })).toBeTruthy();
  });
});
