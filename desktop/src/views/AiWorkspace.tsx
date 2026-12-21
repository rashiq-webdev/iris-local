import "./AiWorkspace.css";
import { useCallback, useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import {
  agentBrain, agentState, agentTask, agentTasks, answerAgentApproval, chooseAgentBrain, pauseAgentTask, resumeAgentTask,
  retryAgentTask, stopAgentTask,
} from "../agentApi";
import type { AgentDetail, AgentEvent, AgentState, AgentStatus, AgentSummary, BrainChoice, StepStatus } from "../agentApi";
import { BRAND } from "../branding";
import { clock, relative } from "../time";
import { confirmAsk } from "../ui/ask";
import type { Section } from "../nav";

export const OFF_TEXT = "Autonomous mode is off. Turn it on in Settings.";
export const NOT_WIRED_TEXT =
  "Autonomous mode is on, but the agent loop is not connected in this build yet, so new work cannot start.";

const LABELS: Record<AgentStatus, string> = {
  queued: "Queued", running: "Running", waiting_approval: "Needs your OK", paused: "Paused", done: "Done",
  cancelled: "Stopped by you", failed: "Failed", blocked: "Blocked", stopped: "Stopped (budget)", incomplete: "Incomplete",
};
const ENDED = new Set<string>(["done", "cancelled", "failed", "blocked", "stopped", "incomplete"]);
const RETRYABLE = new Set(["failed", "cancelled"]);
const STEP_LABELS: Record<StepStatus, string> = {
  pending: "Waiting", running: "Working", done: "Done", failed: "Failed", blocked: "Blocked", skipped: "Replaced",
};
const STEP_MARK: Record<StepStatus, string> = { pending: "○", running: "◐", done: "✓", failed: "✕", blocked: "⊘", skipped: "–" };
const HISTORY_FILTERS = [
  { id: "", label: "All finished" }, { id: "done", label: "Done" }, { id: "failed", label: "Failed" },
  { id: "cancelled", label: "Stopped by you" },
] as const;

export function duration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total} s`;
  const minutes = Math.floor(total / 60);
  return total < 3600 ? `${minutes} min ${total % 60} s` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

export function percent(progress: number): number {
  return Math.round(Math.min(1, Math.max(0, progress)) * 100);
}

/** The control states for one task: what the buttons may do right now, and why not. */
export function controls(task: Pick<AgentSummary, "status" | "paused" | "cancel_requested" | "state">, wired: boolean) {
  const over = ENDED.has(task.status);
  return {
    pause: !over && !task.paused && !task.cancel_requested && task.status !== "paused",
    resume: task.status === "paused" && wired,
    stop: !over && !task.cancel_requested,
    retry: RETRYABLE.has(task.state) && wired,
    why: task.cancel_requested && !over ? "Stopping at the next safe point." : "",
  };
}

type Line = { id: number; time: number; tone: "info" | "ok" | "bad" | "warn"; text: string };

/** One short, readable line for an event; events that say nothing a person needs are skipped. */
export function feedLine(event: AgentEvent): Line | null {
  const d = event.data as Record<string, unknown>;
  const text = (key: string) => (typeof d[key] === "string" ? (d[key] as string) : "");
  const base = { id: event.id, time: event.time };
  switch (event.kind) {
    case "agent.plan": return { ...base, tone: "info", text: `Planned ${String(d.steps ?? "")} steps.` };
    case "agent.step_started": return { ...base, tone: "info", text: `Started: ${text("title")}` };
    case "agent.tool_call": return { ...base, tone: "info", text: `Using ${text("tool")}${text("args") && text("args") !== "{}" ? ` ${text("args")}` : ""}` };
    case "agent.tool_result":
      return { ...base, tone: d.ok ? "ok" : "bad",
        text: `${text("tool")}: ${d.duplicate ? "already done, not repeated. " : d.denied ? "refused. " : d.ok ? "" : "failed. "}${text("text")}`.trim() };
    case "agent.approval_needed": return { ...base, tone: "warn", text: `Waiting for your OK: ${text("summary")}` };
    case "agent.step_done":
      return d.status ? { ...base, tone: "bad", text: `${text("title")} ${String(d.status)}: ${text("reason")}` }
        : { ...base, tone: "ok", text: `Finished: ${text("title")}` };
    case "agent.replanned": return { ...base, tone: "warn", text: d.change === "replace" ? `Changed the plan: ${text("why")}` : `Trying again: ${text("why")}` };
    case "agent.paused": return { ...base, tone: "warn", text: "Paused." };
    case "agent.resumed": return { ...base, tone: "info", text: "Continued from where it stopped." };
    case "agent.final": return { ...base, tone: d.status === "completed" ? "ok" : "bad", text: `Ended: ${text("status")}${text("reason") ? ` (${text("reason")})` : ""}` };
    case "approval_answered": return { ...base, tone: d.allowed ? "ok" : "warn", text: d.allowed ? "You allowed it." : "You declined it." };
    case "cancelled": return { ...base, tone: "warn", text: "Stopped." };
    default: return null;
  }
}

export function currentAction(events: AgentEvent[]): string {
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i];
    const d = event.data as Record<string, unknown>;
    if (event.kind === "agent.tool_call") return `Using ${String(d.tool ?? "a tool")}`;
    if (event.kind === "agent.approval_needed") return "Waiting for your OK";
    if (event.kind === "agent.step_started") return `Working on: ${String(d.title ?? "")}`;
    if (event.kind === "agent.step_done" || event.kind === "agent.final") return "";
  }
  return "";
}

function message(failure: unknown) {
  return failure instanceof Error ? failure.message : String(failure);
}

export default function AiWorkspace({ client, visible, onOpen }: {
  client: JarvisClient; visible: boolean; onOpen?: (section: Section, tab?: string) => void;
}) {
  const [agent, setAgent] = useState<AgentState | null>(null);
  const [view, setView] = useState<"active" | "history">("active");
  const [filter, setFilter] = useState("");
  const [query, setQuery] = useState("");
  const [list, setList] = useState<AgentSummary[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [brain, setBrain] = useState<BrainChoice | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const refreshNow = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!visible) return;
    let live = true;
    let issued = 0;
    let applied = 0;

    async function refresh() {
      const request = ++issued;
      try {
        const state = await agentState(client);
        if (!live || request < applied) return;
        setAgent(state);
        if (!state.enabled) {
          applied = request;
          setList([]);
          setDetail(null);
          setError("");
          return;
        }
        const [listing, picked, choice] = await Promise.all([
          agentTasks(client, view === "history" ? { state: filter, q: query } : { limit: 50 }, view === "history"),
          selected ? agentTask(client, selected) : Promise.resolve(null),
          agentBrain(client),
        ]);
        if (!live || request < applied) return;
        applied = request;
        if (listing.enabled) setList(view === "history" ? listing.tasks : listing.tasks.filter((task) => !ENDED.has(task.status) || task.updated > Date.now() / 1000 - 3600));
        setDetail(picked && picked.enabled ? picked.task : null);
        if (choice.enabled) setBrain(choice);
        setError("");
      } catch (failure) {
        if (live && request >= applied) setError(message(failure));
      }
    }

    refreshNow.current = () => void refresh();
    void refresh();
    const timer = setInterval(() => void refresh(), 2500);
    return () => {
      live = false;
      refreshNow.current = null;
      clearInterval(timer);
    };
  }, [client, visible, view, filter, query, selected]);

  const act = useCallback(async (work: () => Promise<unknown>, done = "") => {
    setBusy(true);
    try {
      await work();
      setNotice(done);
      setError("");
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
      refreshNow.current?.();
    }
  }, []);

  const wired = agent?.wired === true;
  const enabled = agent?.enabled === true;

  return (
    <div className="aiw-page">
      <header className="aiw-heading">
        <h1>AI workspace</h1>
        <p>Bigger jobs {BRAND.assistant} does on its own: the plan, each step, what it is doing now, and where it needs you.</p>
      </header>

      {agent === null && !error && <p className="aiw-empty" role="status">Loading…</p>}
      {error && <p className="aiw-error" role="alert">{error}</p>}
      {notice && <p className="aiw-notice" role="status">{notice}</p>}

      {agent && !enabled && (
        <section className="card aiw-off" aria-labelledby="aiw-off-title">
          <h2 id="aiw-off-title">{OFF_TEXT}</h2>
          <p className="muted">While it is off, {BRAND.assistant} answers one request at a time as before and starts no background plans.</p>
          {onOpen && <button type="button" className="primary" onClick={() => onOpen("settings", "general")}>Open Settings</button>}
        </section>
      )}

      {enabled && !wired && <p className="aiw-warning" role="status">{NOT_WIRED_TEXT}</p>}

      {enabled && (
        <div className="aiw-grid">
          <div className="aiw-side">
            <BrainSelector brain={brain} busy={busy}
              onChoose={(name) => void act(() => chooseAgentBrain(client, name), "Brain changed.")} />
            <section className="card aiw-list" aria-label="Tasks">
              <div className="aiw-tabs" role="tablist" aria-label="Which tasks">
                {(["active", "history"] as const).map((id) => (
                  <button key={id} type="button" role="tab" aria-selected={view === id} className="aiw-tab"
                    onClick={() => { setView(id); setList(null); setSelected(null); setDetail(null); }}>
                    {id === "active" ? "Current" : "History"}
                  </button>
                ))}
              </div>
              {view === "history" && (
                <div className="aiw-filters">
                  <label>
                    <span className="aiw-sr">Show</span>
                    <select value={filter} onChange={(event) => { setFilter(event.target.value); setList(null); }}>
                      {HISTORY_FILTERS.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                    </select>
                  </label>
                  <label>
                    <span className="aiw-sr">Search titles</span>
                    <input type="search" placeholder="Search" value={query}
                      onChange={(event) => { setQuery(event.target.value); setList(null); }} />
                  </label>
                </div>
              )}
              {list === null ? <p className="aiw-empty" role="status">Loading…</p>
                : list.length === 0 ? (
                  <p className="aiw-empty">{view === "history" ? "No finished tasks match." : "Nothing running. Ask for something bigger in Ask Iris and it will show up here."}</p>
                ) : (
                  <ul className="aiw-tasks">
                    {list.map((task) => (
                      <li key={task.id}>
                        <button type="button" className="aiw-task" aria-pressed={selected === task.id}
                          onClick={() => { setSelected(selected === task.id ? null : task.id); setDetail(null); }}>
                          <span className="aiw-task-title">{task.title || "Task"}</span>
                          <span className="aiw-badge" data-status={task.status}>{LABELS[task.status] ?? task.status}</span>
                          <span className="aiw-meter" aria-hidden="true"><span style={{ width: `${percent(task.progress)}%` }} /></span>
                          <small>{task.steps_done} of {task.steps_total} steps · {relative(task.updated)}</small>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
            </section>
          </div>

          <div className="aiw-main">
            {!selected ? <p className="card aiw-empty">Select a task to see its plan and progress.</p>
              : !detail ? <p className="card aiw-empty" role="status">Loading task…</p>
              : <TaskPanel task={detail} wired={wired} busy={busy}
                  onPause={() => void act(() => pauseAgentTask(client, detail.id), "Pausing at the next safe point.")}
                  onResume={() => void act(() => resumeAgentTask(client, detail.id), "Continuing.")}
                  onStop={async () => {
                    if (await confirmAsk(`Stop "${detail.title || "this task"}"? Work already done stays done.`,
                      { title: "Stop task", action: "Stop", danger: true })) void act(() => stopAgentTask(client, detail.id), "Stopping.");
                  }}
                  onRetry={() => void act(async () => {
                    const made = await retryAgentTask(client, detail.id);
                    setView("active");
                    setSelected(made.task_id);
                    setDetail(null);
                    setNotice(made.existing ? "That task was already retried; showing it." : "Started again. Steps already finished are not repeated.");
                  })}
                  onAnswer={(approval, allow) => void act(() => answerAgentApproval(client, detail.id, approval, allow),
                    allow ? "Allowed." : "Declined.")} />}
          </div>
        </div>
      )}
    </div>
  );
}

function BrainSelector({ brain, busy, onChoose }: { brain: BrainChoice | null; busy: boolean; onChoose: (name: string) => void }) {
  if (!brain) return null;
  return (
    <section className="card aiw-brain">
      <h2 id="aiw-brain-title">Brain</h2>
      <select aria-labelledby="aiw-brain-title" value={brain.active} disabled={busy} onChange={(event) => onChoose(event.target.value)}>
        {brain.profiles.map((profile) => (
          <option key={profile.name} value={profile.name} disabled={!profile.valid && profile.name !== brain.active}>
            {profile.name}{profile.model ? ` · ${profile.model}` : ""}{profile.experimental ? " (experimental)" : ""}{profile.valid ? "" : " · not ready"}
          </option>
        ))}
      </select>
      <p className="muted small">
        {brain.profiles.find((profile) => profile.name === brain.active)?.purpose ?? ""}
        {!brain.installed_known && " Could not check which models are installed."}
      </p>
    </section>
  );
}

function TaskPanel({ task, wired, busy, onPause, onResume, onStop, onRetry, onAnswer }: {
  task: AgentDetail; wired: boolean; busy: boolean; onPause: () => void; onResume: () => void; onStop: () => void;
  onRetry: () => void; onAnswer: (approval: string, allow: boolean) => void;
}) {
  const can = controls(task, wired);
  const steps = task.plan?.steps ?? [];
  const titles = new Map(steps.map((step) => [step.id, step.title]));
  const feed = task.events.map(feedLine).filter((line): line is Line => line !== null).slice(-40);
  const now = currentAction(task.events);
  const limits = task.budget.limits;
  const pct = percent(task.progress);
  const live = ENDED.has(task.status) ? `${LABELS[task.status]}.` : `${task.steps_done} of ${task.steps_total} steps done, ${pct} percent.${task.current ? ` Now: ${task.current}.` : ""}`;

  return (
    <article className="aiw-detail" aria-labelledby="aiw-task-title">
      <section className="card">
        <div className="aiw-head">
          <div>
            <h2 id="aiw-task-title">{task.title || "Task"}</h2>
            <span className="aiw-badge" data-status={task.status}>{LABELS[task.status] ?? task.status}</span>
          </div>
          <div className="aiw-buttons" role="group" aria-label="Task controls">
            <button type="button" disabled={busy || !can.pause} onClick={onPause}>Pause</button>
            <button type="button" disabled={busy || !can.resume} onClick={onResume}
              title={task.status === "paused" && !wired ? NOT_WIRED_TEXT : undefined}>Resume</button>
            <button type="button" className="danger" disabled={busy || !can.stop} onClick={onStop}>Stop</button>
            <button type="button" disabled={busy || !can.retry} onClick={onRetry}
              title={RETRYABLE.has(task.state) && !wired ? NOT_WIRED_TEXT : "Start again; finished steps are not repeated"}>Retry</button>
          </div>
        </div>
        {can.why && <p className="muted small">{can.why}</p>}
        {task.error && <p className="aiw-error">{task.error}</p>}
        <p className="aiw-sr" role="status" aria-live="polite">{live}</p>
        <div className="aiw-progress">
          <progress max={100} value={pct} aria-label="Task progress">{pct}%</progress>
          <span>{task.steps_done} of {task.steps_total} steps · {pct}%</span>
        </div>
        {now && !ENDED.has(task.status) && <p className="aiw-now"><strong>Now:</strong> {now}</p>}
        <dl className="aiw-budget" aria-label="Budget used">
          <div><dt>Actions</dt><dd>{task.budget.actions}{limits.actions ? ` of ${limits.actions}` : ""}</dd></div>
          <div><dt>Time</dt><dd>{duration(task.budget.elapsed)}{limits.wall_seconds ? ` of ${duration(limits.wall_seconds)}` : ""}</dd></div>
          <div><dt>Tokens</dt><dd>{task.budget.tokens}{limits.tokens ? ` of ${limits.tokens}` : ""}</dd></div>
          <div><dt>Retries</dt><dd>{task.budget.retries}{limits.retries !== undefined ? ` of ${limits.retries}` : ""}</dd></div>
        </dl>
      </section>

      {task.approval && (
        <section className="card aiw-approval" role="alertdialog" aria-labelledby="aiw-approval-title" aria-describedby="aiw-approval-text">
          <h3 id="aiw-approval-title">Needs your OK</h3>
          <pre id="aiw-approval-text" className="aiw-action">{task.approval.summary}</pre>
          <div className="aiw-buttons">
            <button type="button" className="primary" disabled={busy} onClick={() => onAnswer(task.approval!.id, true)}>Approve</button>
            <button type="button" className="danger" disabled={busy} onClick={() => onAnswer(task.approval!.id, false)}>Deny</button>
          </div>
        </section>
      )}

      <section className="card">
        <details open={!ENDED.has(task.status)}>
          <summary><h3>Plan{task.plan && task.plan.revision > 0 ? ` (changed ${task.plan.revision} time${task.plan.revision === 1 ? "" : "s"})` : ""}</h3></summary>
          {steps.length === 0 ? <p className="aiw-empty">The plan is not ready yet.</p> : (
            <ol className="aiw-steps">
              {steps.map((step) => (
                <li key={step.id} data-status={step.status} aria-label={`${step.title}: ${STEP_LABELS[step.status]}`}>
                  <span className="aiw-mark" aria-hidden="true">{STEP_MARK[step.status]}</span>
                  <span>
                    <strong>{step.title}</strong> <span className="aiw-step-state">{STEP_LABELS[step.status]}</span>
                    {step.depends_on.length > 0 && <small>After: {step.depends_on.map((id) => titles.get(id) ?? id).join(", ")}</small>}
                    {step.note && <small>{step.note}</small>}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </details>
      </section>

      <section className="card">
        <h3>Activity</h3>
        {feed.length === 0 ? <p className="aiw-empty">Nothing yet.</p> : (
          <ol className="aiw-feed" role="log" aria-label="Tool activity" aria-live="off">
            {feed.map((line) => (
              <li key={line.id} data-tone={line.tone}><span className="aiw-time">{clock(line.time)}</span> {line.text}</li>
            ))}
          </ol>
        )}
      </section>

      {ENDED.has(task.status) && task.answer && (
        <section className="card aiw-answer" aria-labelledby="aiw-answer-title">
          <h3 id="aiw-answer-title">Answer</h3>
          <p style={{ whiteSpace: "pre-wrap" }}>{task.answer}</p>
        </section>
      )}

      {task.final && (
        <section className="card aiw-final" aria-labelledby="aiw-final-title">
          <h3 id="aiw-final-title">{task.final.status === "completed" ? "Finished" : `Ended: ${task.final.status}`}</h3>
          {task.final.reason && task.final.status !== "completed" && <p className="muted">{task.final.reason}</p>}
          {task.final.contradiction && <p className="aiw-warning">The assistant said it was done, but the results did not show it, so it is not counted as done.</p>}
          <h4>Completed work</h4>
          {task.final.completed.length === 0 ? <p className="aiw-empty">Nothing was completed.</p>
            : <ul>{task.final.completed.map((title) => <li key={title}>{title}</li>)}</ul>}
          <h4>Still open</h4>
          {task.final.unresolved.length === 0 ? <p className="aiw-empty">Nothing is left open.</p> : (
            <ul>{task.final.unresolved.map((item) => <li key={item.step}><strong>{item.title}</strong>: {item.why}</li>)}</ul>
          )}
          <h4>Files mentioned in the results</h4>
          {task.artifacts.length === 0 ? <p className="aiw-empty">None recorded.</p> : (
            <ul className="aiw-files">{task.artifacts.map((file) => <li key={file.path}><code>{file.path}</code></li>)}</ul>
          )}
          {task.artifacts.length > 0 && <p className="muted small">Shown as text: copy a path to open it yourself.</p>}
        </section>
      )}
    </article>
  );
}
