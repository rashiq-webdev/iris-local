import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import { clock, relative } from "../time";
import Reminders from "./Reminders";
import type { Task, TaskEvent } from "../types";
import { confirmAsk } from "../ui/ask";

const FINAL = new Set(["done", "failed", "cancelled"]);
const LABELS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  waiting_approval: "Needs you",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

function eventText(event: TaskEvent): string {
  const data = typeof event.data === "string" ? safeParse(event.data) : event.data;
  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    for (const key of ["text", "error", "summary", "kind"]) {
      if (typeof record[key] === "string" && record[key]) return `${event.kind}: ${record[key]}`;
    }
    const rest = Object.entries(record).map(([key, value]) => `${key} ${String(value)}`).join(", ");
    return rest ? `${event.kind}: ${rest}` : event.kind;
  }
  return event.kind;
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export default function Tasks({ client, visible }: { client: JarvisClient; visible: boolean }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [filter, setFilter] = useState<"active" | "all">("active");
  const [open, setOpen] = useState<string | null>(null);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [error, setError] = useState("");
  const [, setTick] = useState(0);

  async function refresh() {
    try {
      setTasks(await client.tasks());
      if (open) setEvents((await client.task(open)).events);
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }

  useEffect(() => {
    if (!visible) return;
    void refresh();
    const timer = setInterval(() => {
      setTick((tick) => tick + 1);
      void refresh();
    }, 3000);
    return () => clearInterval(timer);
  }, [visible, open]);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
    void refresh();
  }

  const shown = (tasks ?? []).filter((task) => filter === "all" || !FINAL.has(task.state));
  const waiting = (tasks ?? []).filter((task) => task.state === "waiting_approval").length;

  return (
    <div className="tasks">
      <header className="topbar">
        <div>
          <h1>Tasks</h1>
          <p className="muted">
            Work Jarvis does in the background: retries, scheduled jobs and anything that waits. {waiting > 0 && <strong className="warn-text">{waiting} need you.</strong>}
          </p>
        </div>
        <div className="segmented" role="tablist" aria-label="Which tasks">
          {(["active", "all"] as const).map((item) => (
            <button key={item} role="tab" aria-selected={filter === item} className={filter === item ? "on" : ""} onClick={() => setFilter(item)}>
              {item === "active" ? "Active" : "All recent"}
            </button>
          ))}
        </div>
      </header>
      {error && <p className="error">{error}</p>}
      {tasks === null ? (
        <p className="muted">Loading…</p>
      ) : shown.length === 0 ? (
        <p className="muted">{filter === "active" ? "Nothing running or waiting." : "No tasks yet."}</p>
      ) : (
        <ul className="task-list">
          {shown.map((task) => (
            <li key={task.id} className={`task ${task.state}`}>
              <button className="task-head" aria-expanded={open === task.id} onClick={() => setOpen(open === task.id ? null : task.id)}>
                <span className={`pill ${task.state}`}>{LABELS[task.state] ?? task.state}</span>
                <span className="task-title">{task.title || task.kind}</span>
                <span className="muted small">
                  {task.state === "queued" && task.next_run && task.next_run > Date.now() / 1000
                    ? `next try ${relative(task.next_run)}`
                    : relative(task.updated)}
                  {task.attempts > 0 && ` · attempt ${task.attempts}${task.max_attempts ? ` of ${task.max_attempts}` : ""}`}
                </span>
              </button>
              {task.approval && (
                <div className="task-ask">
                  <pre className="summary">{task.approval.summary}</pre>
                  <div className="row">
                    <button className="primary" onClick={() => void act(() => client.answerTask(task.id, task.approval!.id, true))}>
                      Allow
                    </button>
                    <button onClick={() => void act(() => client.answerTask(task.id, task.approval!.id, false))}>Deny</button>
                  </div>
                </div>
              )}
              {open === task.id && (
                <div className="task-body">
                  {task.error && <p className="error">{task.error}</p>}
                  <ol className="timeline">
                    {events.map((event) => (
                      <li key={event.id}>
                        <span className="muted small">{clock(event.time)}</span> {eventText(event)}
                      </li>
                    ))}
                  </ol>
                  {!FINAL.has(task.state) && !task.cancel_requested && (
                    <button
                      className="danger"
                      onClick={async () => {
                        if (await confirmAsk(`Cancel "${task.title || task.kind}"?`, { title: "Cancel task", action: "Cancel task", danger: true })) void act(() => client.cancelTask(task.id));
                      }}
                    >
                      Cancel task
                    </button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
            )}
      <Reminders client={client} visible={visible} />
    </div>
  );
}
