// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { AgentDetail, AgentSummary } from "../agentApi";
import AiWorkspace, { controls, currentAction, duration, feedLine, NOT_WIRED_TEXT, OFF_TEXT } from "./AiWorkspace";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn(async () => true), promptAsk: vi.fn(async () => null) }));

const row: AgentSummary = {
  id: "t1", title: "Tidy downloads", state: "waiting_approval", status: "waiting_approval", paused: false, cancel_requested: false,
  created: 1, updated: Date.now() / 1000, attempts: 1, progress: 0.5, steps_total: 2, steps_done: 1, current: "Delete old files",
  plan_summary: "", error: "", approval: { id: "q1", summary: "delete_files {'path': 'C:/old'}" },
};
const detail: AgentDetail = {
  ...row, prompt: "tidy", wired: true, cursor: 3, artifacts: [{ path: "C:/out/report.txt", tool: "write_file" }],
  plan: { goal: "tidy", revision: 0, steps: [
    { id: "s1", title: "Find old files", status: "done", depends_on: [], attempts: 1, note: "" },
    { id: "s2", title: "Delete old files", status: "running", depends_on: ["s1"], attempts: 1, note: "" },
  ] },
  budget: { actions: 3, tokens: 100, retries: 0, elapsed: 75, limits: { actions: 60, wall_seconds: 1800, tokens: 160000, retries: 4 } },
  final: null,
  events: [
    { id: 1, time: 1, kind: "agent.step_started", data: { title: "Delete old files" } },
    { id: 2, time: 2, kind: "agent.tool_call", data: { tool: "delete_files", args: "{}" } },
    { id: 3, time: 3, kind: "agent.approval_needed", data: { summary: "delete_files" } },
  ],
};

function setup(answers: Record<string, unknown>) {
  const calls: { path: string; body?: unknown }[] = [];
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    calls.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const key = Object.keys(answers).find((prefix) => path.startsWith(prefix));
    return key ? answers[key] : { ok: true };
  });
  render(<AiWorkspace client={{ request } as unknown as JarvisClient} visible onOpen={vi.fn()} />);
  return calls;
}

afterEach(() => cleanup());

describe("AI workspace", () => {
  it("says honestly that autonomous mode is off and starts nothing else", async () => {
    const calls = setup({ "/api/v1/agent/status": { enabled: false, wired: true, message: OFF_TEXT } });
    expect(await screen.findByText(OFF_TEXT)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open Settings" })).toBeTruthy();
    expect(calls.map((call) => call.path)).toEqual(["/api/v1/agent/status"]);
  });

  it("tells the user when the loop is on but not connected", async () => {
    setup({
      "/api/v1/agent/status": { enabled: true, wired: false }, "/api/v1/agent/tasks": { enabled: true, tasks: [] },
      "/api/v1/agent/brain": { enabled: true, active: "auto", profiles: [], installed_known: true },
    });
    expect(await screen.findByText(NOT_WIRED_TEXT)).toBeTruthy();
    expect(await screen.findByText(/Nothing running/)).toBeTruthy();
  });

  it("shows the plan, the live progress, the exact approval text and answers it", async () => {
    const calls = setup({
      "/api/v1/agent/status": { enabled: true, wired: true },
      "/api/v1/agent/tasks/t1": { enabled: true, task: detail },
      "/api/v1/agent/tasks": { enabled: true, tasks: [row] },
      "/api/v1/agent/brain": { enabled: true, active: "auto", installed_known: true,
        profiles: [{ name: "auto", purpose: "Picks the right brain.", model: "", valid: true, problem: null, experimental: false },
          { name: "community", purpose: "x", model: "m", valid: false, problem: "not installed", experimental: true }] },
    });
    fireEvent.click(await screen.findByRole("button", { name: /Tidy downloads/ }));
    expect(await screen.findByText("delete_files {'path': 'C:/old'}")).toBeTruthy();   // the exact action
    expect(screen.getByRole("progressbar", { name: "Task progress" }).getAttribute("value")).toBe("50");
    expect(screen.getByText(/After: Find old files/)).toBeTruthy();
    expect(screen.getByText("Actions").nextSibling?.textContent).toBe("3 of 60");
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((call) => call.path === "/api/v1/agent/tasks/t1/answer"
      && JSON.stringify(call.body) === JSON.stringify({ approval_id: "q1", allow: true }))).toBe(true));
  });
});

describe("final answer", () => {
  it("shows the composed answer of a finished task", async () => {
    const done: AgentSummary = { ...row, state: "done", status: "done", approval: null, progress: 1, steps_done: 2 };
    const finished: AgentDetail = { ...detail, ...done, answer: "notes.txt has 3 lines.",
      final: { status: "completed", reason: "", contradiction: false, completed: ["Find old files"], unresolved: [] } };
    setup({
      "/api/v1/agent/status": { enabled: true, wired: true },
      "/api/v1/agent/tasks/t1": { enabled: true, task: finished },
      "/api/v1/agent/tasks": { enabled: true, tasks: [done] },
      "/api/v1/agent/brain": { enabled: true, active: "auto", profiles: [], installed_known: true },
    });
    fireEvent.click(await screen.findByRole("button", { name: /Tidy downloads/ }));
    expect(await screen.findByText("notes.txt has 3 lines.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Answer" })).toBeTruthy();
  });
});

describe("workspace helpers", () => {
  it("enables only the controls that make sense", () => {
    const base = { paused: false, cancel_requested: false };
    expect(controls({ ...base, status: "running", state: "running" }, true)).toMatchObject({ pause: true, resume: false, stop: true, retry: false });
    expect(controls({ ...base, status: "paused", state: "queued", paused: true }, true)).toMatchObject({ pause: false, resume: true, stop: true });
    expect(controls({ ...base, status: "failed", state: "failed" }, true)).toMatchObject({ pause: false, stop: false, retry: true });
    expect(controls({ ...base, status: "blocked", state: "failed" }, false).retry).toBe(false);          // not connected
    expect(controls({ ...base, status: "done", state: "done" }, true)).toMatchObject({ pause: false, stop: false, retry: false });
    expect(controls({ ...base, status: "running", state: "running", cancel_requested: true }, true).stop).toBe(false);
  });

  it("turns events into short lines and names the current action", () => {
    expect(feedLine({ id: 1, time: 1, kind: "agent.tool_result", data: { tool: "t", ok: true, duplicate: true, text: "r" } })?.text)
      .toBe("t: already done, not repeated. r");
    expect(feedLine({ id: 2, time: 1, kind: "step_started", data: {} })).toBeNull();
    expect(currentAction(detail.events)).toBe("Waiting for your OK");
    expect(currentAction([...detail.events, { id: 4, time: 4, kind: "agent.step_done", data: {} }])).toBe("");
    expect(duration(75)).toBe("1 min 15 s");
  });
});
