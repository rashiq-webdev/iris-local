// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import VideoEngine, { describe as explain, type VideoEngineStatus } from "./VideoEngine";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
import { confirmAsk } from "../ui/ask";

const base: VideoEngineStatus = { engine: "python", accepted: false, installed: true, capable: true, using: "python", reason: "" };

afterEach(() => { cleanup(); vi.clearAllMocks(); });

function client(status: VideoEngineStatus = base) {
  return {
    videoEngine: vi.fn().mockResolvedValue(status),
    setVideoEngine: vi.fn().mockImplementation(async (engine: VideoEngineStatus["engine"]) => ({ ...status, engine })),
  } as unknown as JarvisClient & { videoEngine: ReturnType<typeof vi.fn>; setVideoEngine: ReturnType<typeof vi.fn> };
}

describe("VideoEngine", () => {
  it("shows the current engine and what streaming really uses", async () => {
    render(<VideoEngine client={client()} />);
    expect(await screen.findByText(/Streaming now uses: Python/)).toBeTruthy();
    expect((screen.getByLabelText(/Python \(default\)/) as HTMLInputElement).checked).toBe(true);
  });

  it("asks before choosing native, and does nothing when declined", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client();
    render(<VideoEngine client={c} />);
    fireEvent.click(await screen.findByLabelText(/Native when ready/));
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.setVideoEngine).not.toHaveBeenCalled();
  });

  it("sends the choice with confirmed=true after the owner agrees", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client();
    render(<VideoEngine client={c} />);
    fireEvent.click(await screen.findByLabelText(/Native when ready/));
    await waitFor(() => expect(c.setVideoEngine).toHaveBeenCalledWith("auto", true));
  });

  it("going back to Python needs no confirmation", async () => {
    const c = client({ ...base, engine: "auto", using: "rust" });
    render(<VideoEngine client={c} />);
    fireEvent.click(await screen.findByLabelText(/Python \(default\)/));
    await waitFor(() => expect(c.setVideoEngine).toHaveBeenCalledWith("python", false));
    expect(confirmAsk).not.toHaveBeenCalled();
  });

  it("explains a missing or failing native worker", () => {
    expect(explain({ ...base, installed: false })).toMatch(/not installed/);
    expect(explain({ ...base, capable: false })).toMatch(/failed its checks/);
    expect(explain({ ...base, using: "rust" })).toMatch(/native \(Rust\)/);
  });
});

describe("VideoEngine card", () => {
  it("is folded while the default engine is chosen, and open when another one is", async () => {
    const first = render(<VideoEngine client={client()} />);
    expect((await screen.findByRole("heading", { name: "Screen video engine" })).closest("details")!.open).toBe(false);
    first.unmount();
    render(<VideoEngine client={client({ ...base, engine: "auto" as VideoEngineStatus["engine"] })} />);
    expect((await screen.findByRole("heading", { name: "Screen video engine" })).closest("details")!.open).toBe(true);
  });
});
