// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { VERSION } from "../version";
import type { JarvisClient } from "../api";
import type { SecurityReport } from "../types";
import Settings from "./Settings";
import { BRAND } from "../branding";

vi.mock("@tauri-apps/plugin-autostart", () => ({
  disable: vi.fn(),
  enable: vi.fn(),
  isEnabled: vi.fn().mockResolvedValue(false),
}));
vi.mock("./Appearance", () => ({ default: () => null }));
vi.mock("./VoiceLock", () => ({ default: () => null }));

const report: SecurityReport = {
  mode: "safe",
  modes: ["safe", "assistant", "advanced"],
  grants: [],
  grantable: [],
  approved_roots: [],
  paused: false,
  cloud: { on: false, scope: "safe" },
  voice_lock: { enrolled: false, lock: false, clips: 0 },
  auto_sign_in: false,
  devices: 0,
  skills: {},
  mcp_servers: {},
  wake_word: false,
  audit: [],
};

async function renderSettings(extra: Record<string, unknown> = {}, current?: () => SecurityReport, requestedTab?: { tab: string; nonce: number }) {
  let currentReport = report;
  const client = {
    keys: vi.fn<JarvisClient["keys"]>().mockResolvedValue({ keys: [], claude_endpoint: "" }),
    security: vi.fn<JarvisClient["security"]>().mockImplementation(async () => current ? current() : currentReport),
    health: vi.fn<JarvisClient["health"]>().mockResolvedValue({ ok: true, api: 1, build: "abc123" }),
    setMode: vi.fn<JarvisClient["setMode"]>().mockImplementation(async (mode) => {
      currentReport = { ...currentReport, mode };
      return { ok: true, mode };
    }),
    ...extra,
  };
  render(<Settings client={client as unknown as JarvisClient} status={null} requestedTab={requestedTab} />);
  await screen.findByRole("tablist", { name: "Settings sections" });
  return client;
}

describe("Settings", () => {
  beforeEach(() => {
    window.localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
  });

  afterEach(() => cleanup());

  it("opens the tab Help asked for, and ignores an id the view does not have", async () => {
    await renderSettings({}, undefined, { tab: "voice", nonce: 1 });
    expect(screen.getByRole("tab", { name: "Voice" }).getAttribute("aria-selected")).toBe("true");
    cleanup();
    window.localStorage.clear();
    await renderSettings({}, undefined, { tab: "made-up", nonce: 2 });
    expect(screen.getByRole("tab", { name: "General" }).getAttribute("aria-selected")).toBe("true");
  });

  it("takes a folder pasted from Windows' Copy as path, which puts quotes around it", async () => {
    const approvedFolder = vi.fn().mockResolvedValue({ approved_roots: [] });
    await renderSettings({ approvedFolder });
    const box = screen.getByLabelText("Folder path");
    fireEvent.change(box, { target: { value: '"D:\\My Projects"' } });
    await act(async () => { fireEvent.submit(box.closest("form")!); });
    expect(approvedFolder).toHaveBeenCalledWith("add", "D:\\My Projects");
  });

  it("shows all five settings tabs", async () => {
    await renderSettings();
    const tabs = within(screen.getByRole("tablist", { name: "Settings sections" }));
    expect(tabs.getAllByRole("tab")).toHaveLength(5);
    for (const name of ["General", "Brain", "Voice", "Startup & safety", "About"]) {
      expect(tabs.getByRole("tab", { name })).toBeTruthy();
    }
  });

  it("shows the desktop version, server build and licence in About", async () => {
    await renderSettings();
    fireEvent.click(screen.getByRole("tab", { name: "About" }));
    expect(screen.getByRole("heading", { name: `About ${BRAND.product}` })).toBeTruthy();
    expect(await screen.findByText(VERSION)).toBeTruthy();
    expect(await screen.findByText("abc123")).toBeTruthy();
    expect(screen.getByText(/Apache License 2\.0/)).toBeTruthy();
  });

  it("sets Assistant mode without asking for confirmation", async () => {
    const client = await renderSettings();
    // The test library joins "assistant" and its description without a space, so no \b here.
    await act(async () => fireEvent.click(screen.getByRole("radio", { name: /^assistant/i })));
    expect(client.setMode).toHaveBeenCalledExactlyOnceWith("assistant", false);
  });

  it("turns strict local-only mode on without asking, and off only after confirmation", async () => {
    let on = false;
    const setLocalOnly = vi.fn(async (value: boolean, _confirmed?: boolean) => { on = value; return { ok: true, local_only_mode: value }; });
    await renderSettings({ setLocalOnly }, () => ({ ...report, local_only_mode: on }));
    const toggle = screen.getByRole("checkbox", { name: /Strict local-only mode/ });
    expect(screen.getByText(/stays on your PC/)).toBeTruthy();
    await act(async () => fireEvent.click(toggle));
    expect(setLocalOnly).toHaveBeenCalledExactlyOnceWith(true, false);
    await waitFor(() => expect((screen.getByRole("checkbox", { name: /Strict local-only mode/ }) as HTMLInputElement).checked).toBe(true));
    fireEvent.click(screen.getByRole("checkbox", { name: /Strict local-only mode/ }));
    const dialog = await screen.findByRole("dialog", { name: "Strict local-only mode" });
    expect(setLocalOnly).toHaveBeenCalledTimes(1);
    await act(async () => fireEvent.click(within(dialog).getByRole("button", { name: "Turn off" })));
    expect(setLocalOnly).toHaveBeenLastCalledWith(false, true);
  });

  it("sets Advanced mode only after confirmation", async () => {
    const client = await renderSettings();
    fireEvent.click(screen.getByRole("radio", { name: /^advanced/i }));
    const dialog = await screen.findByRole("dialog", { name: "Advanced mode" });
    expect(client.setMode).not.toHaveBeenCalled();
    await act(async () => fireEvent.click(within(dialog).getByRole("button", { name: "Turn on" })));
    expect(client.setMode).toHaveBeenCalledExactlyOnceWith("advanced", true);
    await waitFor(() => expect(document.body.contains(dialog)).toBe(false));
  });

  it("lists the headings of the General tab, and a press brings that card into view", async () => {
    await renderSettings();
    const jump = document.querySelector(".settings-jump")!;
    await waitFor(() => expect(within(jump as HTMLElement).getByText("Your keys")).toBeTruthy());
    const names = Array.from(jump.querySelectorAll("button")).map((button) => button.textContent);
    expect(names).toContain("Permission mode");
    expect(names).not.toContain("Brain");          // a card of another tab
    fireEvent.click(within(jump as HTMLElement).getByText("Your keys"));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    expect(document.activeElement?.textContent).toBe("Your keys");
  });
});
