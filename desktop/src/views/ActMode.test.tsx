// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import ActMode, { describe as explain, type ActModeStatus } from "./ActMode";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
import { confirmAsk } from "../ui/ask";

const MODES: ActModeStatus["modes"] = [
  { id: "drive", text: "Iris uses your real mouse and keyboard." },
  { id: "background", text: "Iris acts inside the app and leaves your mouse alone." },
  { id: "guide", text: "Iris only shows you where to look." },
  { id: "dry_run", text: "Iris tells you what it would do." },
];
const base: ActModeStatus = {
  act_mode: "background", effective: "background", note: "", legacy: { dry_run: false, guide_mode: false },
  drive_consent: { required: true, granted: false }, modes: MODES,
};

afterEach(() => { cleanup(); vi.clearAllMocks(); });

function client(status: ActModeStatus = base) {
  return {
    actMode: vi.fn().mockResolvedValue(status),
    setActMode: vi.fn().mockImplementation(async (mode: ActModeStatus["act_mode"]) => ({ ...status, act_mode: mode, effective: mode })),
  } as unknown as JarvisClient & { actMode: ReturnType<typeof vi.fn>; setActMode: ReturnType<typeof vi.fn> };
}

describe("ActMode", () => {
  it("shows the four modes with plain-language descriptions and the current one", async () => {
    render(<ActMode client={client()} />);
    expect(await screen.findByText(/leaves your mouse alone/)).toBeTruthy();
    expect(screen.getByText(/only shows you where to look/)).toBeTruthy();
    expect(screen.getByText(/tells you what it would do/)).toBeTruthy();
    expect((screen.getByLabelText(/Background/) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByRole("status").textContent).toContain("Acting now: Background.");
  });

  it("switches to a mode that never uses the pointer without asking", async () => {
    const c = client();
    render(<ActMode client={c} />);
    fireEvent.click(await screen.findByLabelText(/Guide/));
    await waitFor(() => expect(c.setActMode).toHaveBeenCalledWith("guide", false));
    expect(confirmAsk).not.toHaveBeenCalled();
  });

  it("asks before Drive and does nothing when declined", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client();
    render(<ActMode client={c} />);
    fireEvent.click(await screen.findByLabelText(/Drive/));
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.setActMode).not.toHaveBeenCalled();
  });

  it("sends Drive with confirmed=true after the owner agrees", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client();
    render(<ActMode client={c} />);
    fireEvent.click(await screen.findByLabelText(/Drive/));
    await waitFor(() => expect(c.setActMode).toHaveBeenCalledWith("drive", true));
  });

  it("says when the mode in force differs from the one chosen", () => {
    const text = explain({ ...base, act_mode: "drive", effective: "background", note: "Drive mode needs your one-time OK" });
    expect(text).toContain("Chosen: Drive. Acting now: Background");
    expect(text).toContain("one-time OK");
  });

  it("shows an error from the PC instead of crashing", async () => {
    const c = client();
    c.actMode.mockRejectedValue(new Error("PC only"));
    render(<ActMode client={c} />);
    expect(await screen.findByText("PC only")).toBeTruthy();
  });
});
