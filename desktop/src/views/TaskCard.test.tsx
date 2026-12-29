// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { IrisClient } from "../api";
import type { Status } from "../types";
import { currentSteps, TaskCard } from "./TaskCard";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

const step = (title: string, status: string, note = "") => ({ id: title, title, status, note, depends_on: [], attempts: 1 });
const answer = (state: string, steps: unknown[], more = {}) => ({ enabled: true, task: { id: "t1", state, status: state, plan: { steps }, ...more } });
const tick = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it("moves with the task and stops asking once it ended", async () => {
  const replies = [
    answer("running", []),
    answer("running", [step("Open Chrome", "running"), step("Search", "pending")]),
    answer("running", [step("Open Chrome", "done"), step("Search", "running")]),
    answer("done", [step("Open Chrome", "done"), step("Search", "done")], { answer: "Found it." }),
  ];
  const request = vi.fn(async () => replies.shift());
  render(<TaskCard client={{ request } as unknown as IrisClient} id="t1" onRetried={() => {}} />);
  await tick();
  expect(screen.getByRole("status").textContent).toBe("Working out the steps…");
  await tick(1200);
  expect(screen.getByRole("status").textContent).toBe("Step 1 of 2");
  await tick(1200);
  expect(screen.getByRole("status").textContent).toBe("Step 2 of 2");
  await tick(1200);
  expect(screen.getByRole("status").textContent).toBe("Done, all 2 steps");
  expect(screen.getByText("Found it.")).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
  await tick(10_000);
  expect(request).toHaveBeenCalledTimes(4);
});

it("keeps its place while the PC is away, then carries on", async () => {
  let away = false;
  const request = vi.fn(async () => { if (away) throw new Error("offline"); return answer("running", [step("Search", "running")]); });
  render(<TaskCard client={{ request } as unknown as IrisClient} id="t1" onRetried={() => {}} />);
  await tick();
  away = true;
  await tick(2500);
  expect(screen.getByRole("status").textContent).toBe("Step 1 of 1");
  expect(request.mock.calls.length).toBeGreaterThan(2);
});

it("asks in the chat, sends the answer, and offers another try after a failure", async () => {
  let task = answer("waiting_approval", [step("Delete", "running")], { approval: { id: "a1", summary: "Delete notes.txt" } });
  const request = vi.fn(async (path: string, _options?: { body?: string }) => path.endsWith("/retry") ? { ok: true, task_id: "t2" } : path.endsWith("/answer") ? { ok: true } : task);
  const onRetried = vi.fn();
  render(<TaskCard client={{ request } as unknown as IrisClient} id="t1" onRetried={onRetried} />);
  await tick();
  expect(screen.getByText("Delete notes.txt")).toBeTruthy();
  task = answer("failed", [step("Delete", "failed", "retries used up: delete_file: file is open")]);
  fireEvent.click(screen.getByRole("button", { name: "Allow once" }));
  await tick();
  const sent = request.mock.calls.find(([path]) => path.endsWith("/answer"));
  expect(JSON.parse(sent![1]!.body!)).toEqual({ approval_id: "a1", allow: true });
  expect(screen.getByRole("status").textContent).toBe("Not finished: 0 of 1 steps done");
  expect(screen.getByText("File is open")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await tick();
  expect(onRetried).toHaveBeenCalledWith("t2");
});

it("shows only this question's tools", () => {
  const status = { steps: [{ tool: "open_app", event: "done" }, { tool: "", event: "request", details: "find it" },
    { tool: "search_files", event: "running" }, { tool: "search_files", event: "done" }, { tool: "read_file", event: "running" }] } as unknown as Status;
  expect(currentSteps(status, "find it").map(({ title, mark }) => [title, mark])).toEqual([["Search files", "done"], ["Read file", "working"]]);
  expect(currentSteps(status, "other")).toEqual([]);
});
