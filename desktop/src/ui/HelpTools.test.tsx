// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { HelpClient } from "../helpApi";
import { WORDS } from "../help";
import QuickCheck from "./HelpQuickCheck";
import SupportReportPanel from "./HelpSupport";

beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

function client(handler: (path: string, body: Record<string, unknown>) => unknown) {
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) : {};
    calls.push({ path, body });
    return handler(path, body);
  });
  return { calls, client: { request } as unknown as HelpClient };
}

it("quick check reads nothing until the click, previews, then runs on the previewed values and offers verified buttons", async () => {
  const { calls, client: c } = client((path) => path.endsWith("/diagnostics/preview")
    ? { snapshot: { installed_model_count: 0 }, rows: [{ field: "installed_model_count", value: "0" }], note: "n" }
    : { findings: [{ flow_id: "no_model_installed", title: "No model installed", question: "q", explanation: "No model is installed yet.", article_id: "ai.no-model-installed",
        next_actions: [{ type: "navigate", action: "desktop.open_ai_hub", params: { tab: "explore" } }, { type: "instruction", text: "x" }] }], checked: 21, inconclusive: 3 });
  const onNavigate = vi.fn();
  render(<QuickCheck client={c} words={WORDS.en} onNavigate={onNavigate} />);
  expect(calls).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Run quick check" }));
  expect(calls).toHaveLength(0); // opening the panel reads nothing
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Read PC status (read-only)" })); });
  expect(calls[0]).toEqual({ path: "/api/v1/help/diagnostics/preview", body: { confirmed: true } });
  expect(screen.getByText("installed_model_count")).toBeTruthy();
  expect(calls).toHaveLength(1); // preview shown, checks not run yet
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Check with these values" })); });
  expect(calls[1]).toEqual({ path: "/api/v1/help/troubleshoot/quick", body: { snapshot: { installed_model_count: 0 } } });
  expect(screen.getByText(/No model is installed yet/)).toBeTruthy();
  expect(screen.getByText(/3 checks could not tell/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open the AI Hub" }));
  expect(onNavigate).toHaveBeenCalledWith("ai-hub", "explore");
});

it("support report: preview first, saves only the previewed digest, never offers to send", async () => {
  const { calls, client: c } = client((_p, body) => body.action === "preview"
    ? { text: "IRIS Local support report\nplatform: windows\n", digest: "abc", rows: [], error_codes: [], sources_failed: [] }
    : { file: "iris-support-report-1.txt", folder: "C:\\data\\support_reports", digest: "abc" });
  render(<SupportReportPanel client={c} words={WORDS.en} />);
  expect(calls).toHaveLength(0);
  expect(screen.queryByRole("button", { name: /send|upload|email/i })).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Preview report" })); });
  expect(calls[0].body).toEqual({ action: "preview", confirmed: true });
  expect(screen.getByText(/platform: windows/)).toBeTruthy();
  expect(calls).toHaveLength(1);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save report file" })); });
  expect(calls[1].body).toEqual({ action: "save", digest: "abc", confirmed: true });
  expect(screen.getByRole("status").textContent).toContain("iris-support-report-1.txt");
  expect(screen.getByRole("status").textContent).toContain("not sent");
});

it("support report asks for a new review when the status changed", async () => {
  const { client: c } = client((_p, body) => {
    if (body.action === "preview") return { text: "t", digest: "abc", rows: [], error_codes: [], sources_failed: [] };
    throw new Error("The report changed since you looked at it. Review it again before saving.");
  });
  render(<SupportReportPanel client={c} words={WORDS.en} />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Preview report" })); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save report file" })); });
  expect(screen.getByRole("alert").textContent).toBe("Review the report again before saving.");
  expect(screen.getByRole("button", { name: "Preview report" })).toBeTruthy();
});
