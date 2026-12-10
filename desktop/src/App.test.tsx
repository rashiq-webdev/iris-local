// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// A stand-in JarvisClient: health and sign-in succeed, the event feed reports `status`, and every other call stays
// pending (each view then shows its loading state), so only the shell's own behaviour is under test.
const status = {
  busy: false, steps: [], pending: null as null | { id: string; summary: string },
  claude_approvals: [] as unknown[],
};
const link = { connected: true };
// What the stand-in answers to client.request: by default nothing (every call stays pending, so only the shell is under test).
const server = { handler: null as null | ((path: string, init?: RequestInit) => Promise<unknown>), calls: [] as { path: string; body: Record<string, unknown> }[] };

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
          if (name === "request" && server.handler) {
            return (path: string, init?: RequestInit) => {
              server.calls.push({ path, body: typeof init?.body === "string" ? JSON.parse(init.body) : {} });
              return server.handler!(path, init);
            };
          }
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

import App, { MODEL_STEP_DONE } from "./App";
import { BRAND } from "./branding";
import { freshStatus } from "./views/setupFixture";

async function start() {
  render(<App />);
  await act(async () => undefined);
  await act(async () => undefined);
}

function go(label: string) {
  fireEvent.click(screen.getByRole("button", { name: label }));
}

// The left rail (six items + Help) and the sub-navigation at the top of a parent page.
const rail = () => within(screen.getByRole("navigation", { name: "App navigation" }));
const sub = () => within(screen.getByRole("navigation", { name: /sections$/ }));
function openRail(label: string) {
  fireEvent.click(rail().getByRole("button", { name: label }));
}
function railCurrent(label: string) {
  return rail().getByRole("button", { name: label }).getAttribute("aria-current");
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
    server.handler = null;
    server.calls = [];
  });
  afterEach(() => cleanup());

  it("shows exactly six items in order and one docked Help, with the full tagline", async () => {
    await start();
    const nav = screen.getByRole("navigation", { name: "App navigation" });
    expect(within(nav).getAllByRole("button").map((button) => button.textContent))
      .toEqual(["Home", "Ask Iris", "AI Hub", "Devices", "Activity", "Settings"]);
    expect(screen.getByRole("button", { name: "Help" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Help" })).toHaveLength(1);
    expect(screen.getByText("Private AI on your computer")).toBeTruthy();
    expect(within(screen.getByRole("banner")).getByRole("button", { name: "Search Ctrl K" }).textContent).toContain("Search commands, models, or devices");
    expect(screen.getByText("· Windows PC")).toBeTruthy();
    expect(railCurrent("Home")).toBe("page");
    for (const other of ["Ask Iris", "AI Hub", "Devices", "Activity", "Settings"]) expect(railCurrent(other)).toBeNull();
  });

  it("opens every section under its parent, and the rail highlights only the parent", async () => {
    await start();
    const parents: [string, string][] = [
      ["Home", "Overview"], ["Home", BRAND.live + " (preview)"],
      ["AI Hub", "Models and brains"], ["AI Hub", "Memory"],
      ["Devices", "My devices"], ["Devices", "Files"], ["Devices", "Phone screen"], ["Devices", "Notifications"],
      ["Activity", "Tasks"], ["Activity", "Developer"],
      ["Settings", "General"], ["Settings", "Security"], ["Settings", "Companion"],
    ];
    for (const [parent, label] of parents) {
      if (railCurrent(parent) !== "page") openRail(parent);
      await act(async () => undefined);
      fireEvent.click(sub().getByRole("button", { name: label }));
      await act(async () => undefined);
      expect(sub().getByRole("button", { name: label }).getAttribute("aria-current")).toBe("page");
      expect(railCurrent(parent)).toBe("page");
      expect(rail().getAllByRole("button").filter((button) => button.getAttribute("aria-current") === "page")).toHaveLength(1);
    }
    openRail("Ask Iris");
    expect(railCurrent("Ask Iris")).toBe("page");
    expect(screen.queryByRole("navigation", { name: /sections$/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Help" }));
    await act(async () => undefined);
    expect(screen.getByRole("button", { name: "Help" }).getAttribute("aria-current")).toBe("page");
  });

  it("keeps the chat (and a Live call in it) alive while other sections are open", async () => {
    await start();
    openRail("Ask Iris");
    const box = screen.getByPlaceholderText(new RegExp(`Message ${BRAND.assistant}`)) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "half-typed request" } });
    openRail("Home");
    await act(async () => undefined);
    openRail("Ask Iris");
    expect((screen.getByPlaceholderText(new RegExp(`Message ${BRAND.assistant}`)) as HTMLTextAreaElement).value).toBe("half-typed request");
  });

  it("shows waiting approvals and agent questions and leads to them", async () => {
    status.pending = { id: "a1", summary: "Close Notepad" };
    status.claude_approvals = [{ id: "c1", kind: "permission", agent: "claude", action: "Run tests", options: [] }];
    await start();
    openRail("Ask Iris");
    go("Approval waiting");
    expect(railCurrent("Home")).toBe("page");
    go("Coding agent asking");
    expect(railCurrent("Activity")).toBe("page");
    expect(sub().getByRole("button", { name: "Developer" }).getAttribute("aria-current")).toBe("page");
  });

  it("Ctrl+K finds a section by name or by what it does", async () => {
    await start();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await act(async () => undefined);
    const box = screen.getByRole("textbox", { name: "Search sections and actions" });
    fireEvent.change(box, { target: { value: "clipboard" } });  // a keyword of Notifications
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(railCurrent("Devices")).toBe("page");
    expect(sub().getByRole("button", { name: "Notifications" }).getAttribute("aria-current")).toBe("page");
  });

  it("Ctrl+K also finds a parent's sub-views by the parent's name and opens a section's inner tab", async () => {
    await start();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    await act(async () => undefined);
    const box = screen.getByRole("textbox", { name: "Search sections and actions" });
    fireEvent.change(box, { target: { value: "activity developer" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await act(async () => undefined);
    expect(railCurrent("Activity")).toBe("page");
    expect(sub().getByRole("button", { name: "Developer" }).getAttribute("aria-current")).toBe("page");
  });

  it(`says plainly when the connection to ${BRAND.assistant} is lost`, async () => {
    link.connected = false;
    await start();
    expect(screen.getByRole("alert").textContent).toContain(`Lost the connection to ${BRAND.assistant}`);
    expect(screen.getByRole("status").textContent).toContain("Reconnecting");
  });

  it("shows Iris Setup once on first run, saved on the server, and never again after it ends", async () => {
    window.localStorage.removeItem(MODEL_STEP_DONE);
    const saved = freshStatus();
    server.handler = async (path, init) => {
      if (path === "/api/v1/setup/update") {
        const body = JSON.parse(String(init?.body));
        if (body.op === "complete") { saved.completed = true; saved.needs_setup = false; saved.resume_at = null; }
      }
      if (path.startsWith("/api/v1/setup/")) return structuredClone(saved);
      return new Promise(() => undefined);
    };
    await start();
    expect(screen.getByRole("heading", { name: `Welcome to ${BRAND.assistant}` })).toBeTruthy();
    expect(server.calls.some(call => call.path === "/api/v1/setup/status")).toBe(true);
    go("Start");
    await act(async () => undefined);
    expect(server.calls.at(-1)).toEqual({ path: "/api/v1/setup/update", body: { op: "step", id: "welcome", state: "done" } });
    // the person finishes (or the server says so): the app opens and keeps the old flags too
    saved.completed = true; saved.needs_setup = false;
    cleanup();
    await start();
    expect(screen.queryByRole("heading", { name: `Welcome to ${BRAND.assistant}` })).toBeNull();
    expect(railCurrent("Home")).toBe("page");
  });

  it("an old WebView flag still means 'done': straight to the app, handed to the server once, no re-onboarding", async () => {
    server.handler = async (path) => path === "/api/v1/setup/update" ? { ...freshStatus(), completed: true, needs_setup: false, resume_at: null } : new Promise(() => undefined);
    await start();
    expect(railCurrent("Home")).toBe("page");
    expect(server.calls[0]).toEqual({ path: "/api/v1/setup/update", body: { op: "import_legacy", model_step: true, live_step: false } });
    expect(window.localStorage.getItem(MODEL_STEP_DONE)).toBe("done");  // the old key is kept, never deleted
  });

  it("a lost WebView profile does not bring setup back for someone the server knows is finished", async () => {
    window.localStorage.removeItem(MODEL_STEP_DONE);
    server.handler = async () => ({ ...freshStatus(), completed: true, needs_setup: false, resume_at: null, source: "existing: conversation" });
    await start();
    expect(screen.queryByRole("heading", { name: `Welcome to ${BRAND.assistant}` })).toBeNull();
    expect(railCurrent("Home")).toBe("page");
  });

  it("'Resume setup' in Settings reopens setup even though the old flag says done", async () => {
    let needs = false;
    server.handler = async (path) => path === "/api/v1/setup/status" || path === "/api/v1/setup/update"
      ? { ...freshStatus(), completed: !needs, needs_setup: needs, resume_at: needs ? "intent" : null } : new Promise(() => undefined);
    await start();
    expect(railCurrent("Home")).toBe("page");
    needs = true;
    await act(async () => { window.dispatchEvent(new CustomEvent("iris-resume-setup")); });
    await act(async () => undefined);
    expect(screen.getByRole("heading", { name: "What would you like help with?" })).toBeTruthy();
  });

  it("an older server with no setup route falls back to the old flags: setup runs from memory and Skip sets them", async () => {
    window.localStorage.removeItem(MODEL_STEP_DONE);
    server.handler = async () => { throw new Error("404"); };
    await start();
    expect(screen.getByRole("heading", { name: `Welcome to ${BRAND.assistant}` })).toBeTruthy();
    go("Start");
    go("Skip");
    go("Continue");
    go("Skip for now");   // the model step, whose hub cannot be read here
    expect(window.localStorage.getItem(MODEL_STEP_DONE)).toBe("done");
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
    expect(railCurrent("Home")).toBe("page");
  });

  it(`opens the ${BRAND.live} step when the app is launched again with --setup-live`, async () => {
    await start();
    expect(screen.queryByRole("heading", { name: new RegExp(BRAND.live) })).toBeNull();
    await act(async () => live.request?.());
    expect(screen.getByRole("heading", { name: new RegExp(BRAND.live) })).toBeTruthy();
  });
});
