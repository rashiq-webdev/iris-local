// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import { type Pill } from "../confirmPill";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn().mockResolvedValue(undefined) }));
import { invoke } from "@tauri-apps/api/core";
import ConfirmPill, { PillCard } from "./ConfirmPill";

afterEach(() => { cleanup(); vi.clearAllMocks(); vi.useRealTimers(); });

const pill: Pill = { id: "p1", seq: 1, summary: "Send the email to Sam. Needs your OK within 5 s or it is cancelled.", seconds: 5, at: 100, left: 5, outcome: "pending", proceeds: false };

describe("PillCard", () => {
  it("shows the sentence, the whole seconds left and both buttons", () => {
    render(<PillCard pill={pill} left={3.2} onTap={() => undefined} reducedMotion={false} />);
    expect(screen.getByText(/Send the email to Sam/)).toBeTruthy();
    expect(screen.getByRole("timer").textContent).toBe("4");
    expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Now" })).toBeTruthy();
    expect(screen.getByText(/Iris stops if you do nothing/)).toBeTruthy();
  });

  it("says a routine pill goes ahead on its own", () => {
    render(<PillCard pill={{ ...pill, proceeds: true }} left={5} onTap={() => undefined} />);
    expect(screen.getByText(/Iris goes ahead when this reaches zero/)).toBeTruthy();
  });

  it("buttons tap now and cancel", () => {
    const onTap = vi.fn();
    render(<PillCard pill={pill} left={5} onTap={onTap} />);
    fireEvent.click(screen.getByRole("button", { name: "Now" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onTap.mock.calls).toEqual([["now"], ["cancel"]]);
  });

  it("Esc cancels, from the pill or from a button", () => {
    const onTap = vi.fn();
    render(<PillCard pill={pill} left={5} onTap={onTap} />);
    fireEvent.keyDown(screen.getByRole("group"), { key: "Escape" });
    fireEvent.keyDown(screen.getByRole("button", { name: "Now" }), { key: "Escape" });
    expect(onTap.mock.calls).toEqual([["cancel"], ["cancel"]]);
  });

  it("Enter on the focused pill means Now", () => {
    const onTap = vi.fn();
    render(<PillCard pill={pill} left={5} onTap={onTap} armMs={0} />);
    const card = screen.getByRole("group");
    fireEvent.focus(card);
    fireEvent.keyDown(card, { key: "Enter" });
    expect(onTap).toHaveBeenCalledWith("now");
  });

  it("ignores Enter that arrives right after the window gets focus, and Enter without focus", () => {
    const onTap = vi.fn();
    render(<PillCard pill={pill} left={5} onTap={onTap} />);
    const card = screen.getByRole("group");
    fireEvent.keyDown(card, { key: "Enter" });
    fireEvent.focus(card);
    fireEvent.keyDown(card, { key: "Enter" });
    expect(onTap).not.toHaveBeenCalled();
  });

  it("Enter on the Cancel button does not also approve", () => {
    const onTap = vi.fn();
    render(<PillCard pill={pill} left={5} onTap={onTap} armMs={0} />);
    fireEvent.focus(screen.getByRole("group"));
    fireEvent.keyDown(screen.getByRole("button", { name: "Cancel" }), { key: "Enter" });
    expect(onTap).not.toHaveBeenCalled();
  });

  it("is reduced-motion aware: no animated bar, a plain width instead", () => {
    const { container, rerender } = render(<PillCard pill={pill} left={2.5} onTap={() => undefined} reducedMotion />);
    expect(screen.getByRole("group").getAttribute("data-reduced-motion")).toBe("true");
    const bar = container.querySelector(".pill-bar span") as HTMLElement;
    expect(bar.style.width).toBe("50%");
    expect(bar.style.animationDuration).toBe("");
    rerender(<PillCard pill={pill} left={2.5} onTap={() => undefined} reducedMotion={false} />);
    expect((container.querySelector(".pill-bar span") as HTMLElement).style.animationDuration).toBe("5s");
  });

  it("follows the system reduced-motion preference by default", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("reduce"), media: query }));
    render(<PillCard pill={pill} left={5} onTap={() => undefined} />);
    expect(screen.getByRole("group").getAttribute("data-reduced-motion")).toBe("true");
    vi.unstubAllGlobals();
  });
});

function fakeClient(feeds: unknown[]) {
  const request = vi.fn().mockImplementation(async (path: string) => {
    if (path.startsWith("/api/v1/guide/pill?")) return feeds.length > 1 ? feeds.shift() : feeds[0];
    return { ok: true };
  });
  return { signedIn: true, signIn: vi.fn(), request } as unknown as JarvisClient & { request: ReturnType<typeof vi.fn> };
}

describe("ConfirmPill page", () => {
  it("shows a pending pill, makes the window clickable, and posts the tap", async () => {
    const client = fakeClient([{ cursor: 1, now: 100, pills: [pill] }]);
    render(<ConfirmPill client={client} />);
    expect(await screen.findByText(/Send the email to Sam/)).toBeTruthy();
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pill_interactive", { on: true }));
    fireEvent.click(screen.getByRole("button", { name: "Now" }));
    await waitFor(() => expect(client.request).toHaveBeenCalledWith("/api/v1/guide/pill/result", { method: "POST", body: JSON.stringify({ id: "p1", result: "now" }) }));
    await waitFor(() => expect(screen.queryByRole("group")).toBeNull());
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pill_interactive", { on: false }));
  });

  it("Cancel posts cancel and does not bring the same pill back on the next poll", async () => {
    const client = fakeClient([{ cursor: 1, now: 100, pills: [pill] }]);
    render(<ConfirmPill client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(client.request).toHaveBeenCalledWith("/api/v1/guide/pill/result", { method: "POST", body: JSON.stringify({ id: "p1", result: "cancel" }) }));
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 800)); });
    expect(screen.queryByRole("group")).toBeNull();
  });

  it("shows nothing for resolved or malformed pills", async () => {
    const client = fakeClient([{ cursor: 3, now: 100, pills: [{ ...pill, outcome: "cancelled" }, { id: "x" }, null] }]);
    render(<ConfirmPill client={client} />);
    await waitFor(() => expect(client.request).toHaveBeenCalled());
    expect(screen.queryByRole("group")).toBeNull();
  });
});
