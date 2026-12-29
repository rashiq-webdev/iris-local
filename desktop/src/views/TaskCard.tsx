import "./TaskCard.css";
import { useEffect, useRef, useState } from "react";
import { ApiError, type IrisClient } from "../api";
import { agentTask, answerAgentApproval, retryAgentTask, stopAgentTask } from "../agentApi";
import type { AgentDetail } from "../agentApi";
import type { Status } from "../types";

export type Mark = "waiting" | "working" | "done" | "failed" | "skipped";
export interface ShownStep { title: string; mark: Mark; note?: string }

const SPOKEN: Record<Mark, string> = { waiting: "not started", working: "working on it", done: "done", failed: "didn't work", skipped: "not done" };
const SIGN: Record<Mark, string> = { waiting: "○", working: "", done: "✓", failed: "✕", skipped: "○" };
const TICK_MS = 1_200;
const ended = (task: AgentDetail) => ["done", "failed", "cancelled"].includes(task.state);

export function taskSteps(task: AgentDetail): ShownStep[] {
  const over = ended(task);
  return (task.plan?.steps ?? []).filter((step) => step.status !== "skipped").map((step) => {
    const mark: Mark = step.status === "done" ? "done" : step.status === "failed" || step.status === "blocked" ? "failed"
      : over ? "skipped" : step.status === "running" ? "working" : "waiting";
    const why = step.note.replace(/^retries used up: /, "").replace(/^[a-z]+(_[a-z]+)+: /, "").trim();
    return { title: step.title, mark, note: mark === "failed" && why ? why[0].toUpperCase() + why.slice(1) : undefined };
  });
}

export function headline(task: AgentDetail, steps: ShownStep[]): string {
  const done = steps.filter((step) => step.mark === "done").length;
  if (task.state === "done") return steps.length > 1 ? `Done, all ${steps.length} steps` : "Done";
  if (task.state === "cancelled") return "Stopped";
  if (ended(task)) return `Not finished: ${done} of ${steps.length} steps done`;
  if (task.approval) return "Waiting for your OK";
  if (task.status === "paused") return "Paused";
  return steps.length ? `Step ${Math.min(done + 1, steps.length)} of ${steps.length}` : "Working out the steps…";
}

/** The tools used so far for the question being answered; another question's steps are never shown as this one's. */
export function currentSteps(status: Status | null, asked: string | undefined): ShownStep[] {
  const rows = (status?.steps ?? []) as { tool?: string; event?: string; details?: string }[];
  const start = rows.map((row) => row.event).lastIndexOf("request");
  if (!asked || start < 0 || (rows[start].details ?? "").trim() !== asked.trim().slice(0, 200).trim()) return [];
  const found: (ShownStep & { tool: string })[] = [];
  for (const { tool, event } of rows.slice(start + 1)) {
    if (!tool) continue;
    const mark: Mark = event === "done" ? "done" : event === "failed" || event === "denied" ? "failed" : "working";
    const words = tool.replace(/_/g, " ");
    const step = { tool, title: words[0].toUpperCase() + words.slice(1), mark };
    const open = found.map((item) => item.tool === tool && item.mark === "working").lastIndexOf(true);
    if (open >= 0) found[open] = step;
    else found.push(step);
  }
  return found.slice(-8);
}

export function StepList({ steps }: { steps: ShownStep[] }) {
  if (!steps.length) return null;
  return (
    <ol className="task-steps">
      {steps.map((step, index) => (
        <li key={index} data-mark={step.mark}>
          <span className="task-mark" aria-hidden="true">{SIGN[step.mark]}</span>
          <span>
            {step.title}<span className="sr-only"> ({SPOKEN[step.mark]})</span>
            {step.note && <small>{step.note}</small>}
          </span>
        </li>
      ))}
    </ol>
  );
}

/** A multi-step task inside the chat, live until it ends: each step, the question it waits on, then its result. */
export function TaskCard({ client, id, onRetried }: { client: IrisClient; id: string; onRetried: (task: string) => void }) {
  const [task, setTask] = useState<AgentDetail | null>(null);
  const [gone, setGone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const look = useRef<() => void>(() => {});

  useEffect(() => {
    let live = true;
    let timer = 0;
    setTask(null);
    setGone(false);
    async function read() {
      window.clearTimeout(timer);
      let again = true;
      try {
        const reply = await agentTask(client, id);
        if (!live) return;
        if (reply.enabled) { setTask(reply.task); again = !ended(reply.task); }
        else { setGone(true); again = false; }
      } catch (error) {
        if (!live) return;
        if (error instanceof ApiError && error.status === 404) { setGone(true); again = false; }  // else: the server is away, keep what is shown
      }
      window.clearTimeout(timer);
      if (again) timer = window.setTimeout(() => void read(), TICK_MS);
    }
    look.current = () => void read();
    void read();
    return () => { live = false; window.clearTimeout(timer); };
  }, [client, id]);

  async function press(work: () => Promise<unknown>) {
    setBusy(true);
    setProblem("");
    try { await work(); } catch (error) { setProblem(error instanceof Error ? error.message : String(error)); }
    look.current();
    setBusy(false);
  }

  if (gone) return <p className="task-card-gone">This task isn't kept on this PC any more.</p>;
  const steps = task ? taskSteps(task) : [];
  const over = task ? ended(task) : false;
  const approval = !over ? task?.approval : null;
  return (
    <section className="task-card" data-asking={approval ? "true" : undefined} aria-label="Task progress">
      <strong role="status">{task ? headline(task, steps) : "Working out the steps…"}</strong>
      {!over && <progress max={Math.max(1, steps.length)} value={steps.length ? steps.filter((step) => step.mark === "done").length : undefined} aria-label="Steps done" />}
      <StepList steps={steps} />
      {approval && <pre className="task-ask">{approval.summary}</pre>}
      {over && task?.answer && <p className="task-answer">{task.answer}</p>}
      {problem && <p className="task-problem" role="alert">{problem}</p>}
      <div className="chat-actions">
        {approval && <button type="button" className="primary chat-small-button" disabled={busy} onClick={() => void press(() => answerAgentApproval(client, id, approval.id, true))}>Allow once</button>}
        {approval && <button type="button" className="chat-small-button" disabled={busy} onClick={() => void press(() => answerAgentApproval(client, id, approval.id, false))}>Deny</button>}
        {task && !over && <button type="button" className="chat-small-button" disabled={busy || !!task.cancel_requested} onClick={() => void press(() => stopAgentTask(client, id))}>{task.cancel_requested ? "Stopping…" : "Stop task"}</button>}
        {over && task?.state !== "done" && <button type="button" className="chat-small-button" disabled={busy} onClick={() => void press(async () => onRetried((await retryAgentTask(client, id)).task_id))}>Try again</button>}
      </div>
    </section>
  );
}
