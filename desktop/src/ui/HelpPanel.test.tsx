// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AskResult, HelpClient } from "../helpApi";
import HelpPanel from "./HelpPanel";

const RESULT: AskResult = {
  mode: "offline", answer: null, matched: true,
  articles: [{ id: "ai.slow", title: "AI is slow", category: "ai-models", difficulty: "beginner", experimental: false, summary: "Close big programs.",
    body: "", steps: ["Open the AI Hub."], troubleshooting: [], flow_id: null, error_codes: [], last_verified_commit: "x", language_shown: "en", tamil_fallback: false, tamil_reviewed: false }],
  sources: [{ id: "ai.slow", title: "AI is slow" }],
  actions: [{ action: "desktop.open_ai_hub", params: {}, target: { screen: "ai-hub" }, label: "Open AI Hub" },
            { action: "desktop.open_section", params: {}, target: { screen: "not-a-screen" }, label: "Open Nowhere" }],
};

function setup(result: AskResult = RESULT) {
  const calls: { path: string; body?: Record<string, unknown> }[] = [];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    calls.push({ path, body: init.body ? JSON.parse(String(init.body)) : undefined });
    return path.endsWith("/ask") ? result : { ok: true };
  });
  const props = { onNavigate: vi.fn(), onOpenArticle: vi.fn(), onOpenCenter: vi.fn() };
  render(<><button>outside</button><HelpPanel client={{ request } as unknown as HelpClient} section="ai-hub" {...props} /></>);
  return { calls, ...props };
}
const press = (init: KeyboardEventInit) => act(() => { window.dispatchEvent(new KeyboardEvent("keydown", init)); });

beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

it("is closed until Ctrl+/ and then shows the screen context chip", () => {
  setup();
  expect(screen.queryByRole("dialog")).toBeNull();
  press({ key: "/", ctrlKey: true });
  expect(screen.getByRole("dialog", { name: "Iris Help" })).toBeTruthy();
  expect(screen.getByTestId("help-context").textContent).toContain("AI Hub");
  expect(document.activeElement).toBe(screen.getByLabelText("Ask Iris for help"));
});

it("asks with the screen as context, rephrase off by default, and shows the offline badge, sources and verified buttons", async () => {
  const { calls, onNavigate } = setup();
  press({ key: "/", ctrlKey: true });
  fireEvent.change(screen.getByLabelText("Ask Iris for help"), { target: { value: "Why is my AI slow?" } });
  await act(async () => { fireEvent.submit(screen.getByLabelText("Ask Iris for help").closest("form")!); });
  expect(calls[0].body).toEqual({ question: "Why is my AI slow?", lang: "en", context: { screen: "ai-hub" }, rewrite: false });
  expect(await screen.findByText("Close big programs.")).toBeTruthy();
  expect(screen.getByTestId("help-mode").textContent).toBe("Works offline: showing help articles");
  expect(screen.getByText(/Based on: AI is slow/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Open Nowhere" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open AI Hub" }));
  expect(onNavigate).toHaveBeenCalledWith("ai-hub");
});

it("shows model text as plain text with the model badge, and the articles' buttons stay the same", async () => {
  const evil = "<img src=x onerror=alert(1)> Open the **security** screen";
  const { onNavigate } = setup({ ...RESULT, mode: "model", answer: evil });
  press({ key: "/", ctrlKey: true });
  fireEvent.click(screen.getByLabelText("Rephrase with the local model"));
  fireEvent.change(screen.getByLabelText("Ask Iris for help"), { target: { value: "slow" } });
  await act(async () => { fireEvent.submit(screen.getByLabelText("Ask Iris for help").closest("form")!); });
  expect(await screen.findByText(evil)).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByTestId("help-mode").textContent).toBe("Rephrased by the local model on this PC");
  expect(screen.getAllByRole("button", { name: /^Open / }).map((b) => b.textContent)).toEqual(["Open article", "Open AI Hub"]);
  expect(onNavigate).not.toHaveBeenCalled();
});

it("rates helpful yes or no", async () => {
  const { calls } = setup();
  press({ key: "/", ctrlKey: true });
  fireEvent.change(screen.getByLabelText("Ask Iris for help"), { target: { value: "slow" } });
  await act(async () => { fireEvent.submit(screen.getByLabelText("Ask Iris for help").closest("form")!); });
  await screen.findByText("Close big programs.");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Yes" })); });
  await waitFor(() => expect(calls.find((c) => c.path.endsWith("/feedback"))?.body).toMatchObject({ kind: "helpful", article_id: "ai.slow" }));
});

it("minimizes to a button, closes with Escape and gives the focus back", () => {
  setup();
  const outside = screen.getByRole("button", { name: "outside" });
  outside.focus();
  press({ key: "/", ctrlKey: true });
  fireEvent.click(screen.getByRole("button", { name: "Minimize" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Iris Help/ }));
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(outside);
});
