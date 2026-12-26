import "./Tasks.css";
import Loading from "../ui/Loading";
import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import { clock, relative } from "../time";
import type { Task, TaskEvent } from "../types";
import { confirmAsk } from "../ui/ask";
import Reminders from "./Reminders";
import { BRAND } from "../branding";

const FINAL = new Set(["done", "failed", "cancelled"]);
const LABELS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  waiting_approval: "Needs your OK",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

const FILTERS = [
  { id: "active", label: "Active" },
  { id: "all", label: "All recent" },
  { id: "running", label: "Running" },
  { id: "waiting_approval", label: "Needs your OK" },
  { id: "queued", label: "Queued" },
  { id: "failed", label: "Failed" },
  { id: "done", label: "Done" },
  { id: "cancelled", label: "Cancelled" },
] as const;

type Filter = (typeof FILTERS)[number]["id"];

function matches(task: Task, filter: Filter) {
  if (filter === "all") return true;
  if (filter === "active") return !FINAL.has(task.state);
  return task.state === filter;
}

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

const ICON_PATHS = {
  task: "M9 5h11M9 12h11M9 19h11M3 5l1 1 2-3M3 12l1 1 2-3M3 19l1 1 2-3",
  events: "M5 5v14M9 5h10M9 12h7M9 19h10",
  close: "m6 6 12 12M18 6 6 18",
};

function TaskIcon({ name }: { name: keyof typeof ICON_PATHS }) {
  return (
    <svg className="tasks-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICON_PATHS[name]} />
    </svg>
  );
}

export default function Tasks({ client, visible }: { client: JarvisClient; visible: boolean }) {
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const [filter, setFilter] = useState<Filter>("active");
  const [open, setOpen] = useState<string | null>(null);
  const [history, setHistory] = useState<{ id: string; events: TaskEvent[] } | null>(null);
  const [error, setError] = useState("");
  const [, setTick] = useState(0);
  const refreshNow = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (!visible) return;
    let live = true;
    let issued = 0;
    let lastList = 0;
    let lastDetail = 0;

    async function refresh() {
      const request = ++issued;
      try {
        const list = await client.tasks();
        if (!live || request < lastList) return;
        lastList = request;
        setTasks(list);
        if (open) {
          const detail = await client.task(open);
          if (!live || request < lastDetail) return;
          setHistory({ id: open, events: detail.events });
        }
        lastDetail = request;
        setError("");
      } catch (failure) {
        if (live && request >= Math.max(lastList, lastDetail)) {
          setError(failure instanceof Error ? failure.message : String(failure));
        }
      }
    }

    refreshNow.current = refresh;
    void refresh();
    const timer = setInterval(() => {
      setTick((tick) => tick + 1);
      void refresh();
    }, 3000);
    return () => {
      live = false;
      refreshNow.current = null;
      clearInterval(timer);
    };
  }, [client, visible, open]);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
    refreshNow.current?.();
  }

  function toggleTask(id: string) {
    setOpen(open === id ? null : id);
    setHistory(null);
  }

  const shown = (tasks ?? []).filter((task) => matches(task, filter));
  const selected = shown.find((task) => task.id === open);
  const waiting = tasks?.filter((task) => task.state === "waiting_approval").length ?? 0;
  const active = tasks?.filter((task) => matches(task, "active")).length;
  const events = selected && history?.id === selected.id ? history.events : null;
  const quiet = tasks !== null && tasks.length === 0;

  return (
    <div className="tasks-page">
      <header className="tasks-heading">
        <div className="tasks-title-line">
          <h1>Activity</h1>
          {!!active && <span className="tasks-total">{active} active</span>}
        </div>
        <p>
          Reminders, and longer jobs {BRAND.assistant} does in the background.{" "}
          {waiting > 0 && <strong className="tasks-waiting">{waiting} need you.</strong>}
        </p>
      </header>

      {error && <p className="tasks-error" role="alert">{error}</p>}

      {/* Nothing has ever run in the background: one calm line, and reminders first (they are what people come here for). The eight
          filters at zero, an empty table and an empty details panel said nothing. (The line is shown after the reminders: Tasks.css.) */}
      {quiet ? (
        <p className="tasks-quiet">Nothing is running in the background. Longer jobs {BRAND.assistant} does for you will show up here.</p>
      ) : (<>
      <div className="tasks-filters" role="tablist" aria-label="Which tasks">
        {FILTERS.map(({ id, label }) => (
          <button key={id} type="button" role="tab" aria-selected={filter === id}
            className="tasks-filter" onClick={() => setFilter(id)}>
            {id !== "active" && id !== "all" && <span className="tasks-dot" data-state={id} aria-hidden="true" />}
            {label}
            {tasks && <span className="tasks-count" aria-hidden="true">{tasks.filter((task) => matches(task, id)).length}</span>}
          </button>
        ))}
      </div>

      <div className="tasks-workspace">
        <div className="tasks-table">
          <div className="tasks-columns tasks-table-head" aria-hidden="true">
            <span>Task</span><span>Status</span><span>Updated / next try</span><span>Actions</span>
          </div>
          {tasks === null ? (
            <Loading className="tasks-empty" />
          ) : shown.length === 0 ? (
            <p className="tasks-empty">
              {filter === "active" ? "Nothing running or waiting." : filter === "all" ? "No tasks yet." : "No tasks with this status."}
            </p>
          ) : (
            <ul className="tasks-list">
              {shown.map((task) => {
                const title = task.title || task.kind;
                const status = LABELS[task.state] ?? task.state;
                const timing = task.state === "queued" && task.next_run && task.next_run > Date.now() / 1000
                  ? `next try ${relative(task.next_run)}`
                  : relative(task.updated);
                const attempt = task.attempts > 0
                  ? `attempt ${task.attempts}${task.max_attempts ? ` of ${task.max_attempts}` : ""}`
                  : "";
                const approval = task.approval;
                const expanded = selected?.id === task.id;

                return (
                  <li key={task.id} className="tasks-columns tasks-row" data-selected={expanded}>
                    <button type="button" className="tasks-row-main" aria-expanded={expanded}
                      aria-label={`${task.state === "waiting_approval" ? "Needs you" : status} ${title} ${timing}${attempt ? ` · ${attempt}` : ""}`}
                      onClick={() => toggleTask(task.id)}>
                      <span className="tasks-name">
                        <TaskIcon name="task" />
                        <span>
                          <strong>{title}</strong>
                          {task.kind && task.kind !== title && <small>{task.kind}</small>}
                        </span>
                      </span>
                      <span className="tasks-status" data-state={task.state}>{status}</span>
                      <span className="tasks-time">{timing}{attempt && <small>{attempt}</small>}</span>
                    </button>

                    <div className="tasks-actions">
                      {approval ? (
                        <>
                          <button className="tasks-allow" onClick={() => void act(() => client.answerTask(task.id, approval.id, true))}>Allow</button>
                          <button onClick={() => void act(() => client.answerTask(task.id, approval.id, false))}>Deny</button>
                        </>
                      ) : (
                        <button aria-expanded={expanded} onClick={() => toggleTask(task.id)}>
                          {expanded ? "Close" : "Open"}
                        </button>
                      )}
                    </div>
                    {approval && <pre className="tasks-summary">{approval.summary}</pre>}
                  </li>
                );
              })}
            </ul>
          )}
          {tasks && <div className="tasks-footer">Showing {shown.length} of {tasks.length} tasks</div>}
        </div>

        <aside className="tasks-inspector" aria-label="Task details">
          <div className="tasks-inspector-head">
            <h2><TaskIcon name="events" />Task details</h2>
            {selected && (
              <button className="tasks-close" aria-label="Close task details" onClick={() => toggleTask(selected.id)}>
                <TaskIcon name="close" />
              </button>
            )}
          </div>
          {selected ? (
            <div className="tasks-detail">
              <div>
                <h3>{selected.title || selected.kind}</h3>
                <span className="tasks-status" data-state={selected.state}>{LABELS[selected.state] ?? selected.state}</span>
              </div>
              {selected.error && <p className="tasks-error">{selected.error}</p>}
              <div>
                <h4>What happened</h4>
                {events === null && !error && <p className="tasks-hint">Loading…</p>}
                {events?.length === 0 && <p className="tasks-hint">Nothing has happened yet.</p>}
                <ol className="tasks-timeline">
                  {events?.map((event) => (
                    <li key={event.id}>
                      <span className="tasks-event-time">{clock(event.time)}</span>
                      {eventText(event)}
                    </li>
                  ))}
                </ol>
              </div>
              {!FINAL.has(selected.state) && !selected.cancel_requested && (
                <button className="tasks-cancel" onClick={async () => {
                  if (await confirmAsk(`Cancel "${selected.title || selected.kind}"?`, {
                    title: "Cancel task", action: "Cancel task", danger: true,
                  })) void act(() => client.cancelTask(selected.id));
                }}>
                  Cancel task
                </button>
              )}
            </div>
          ) : (
            <p className="tasks-empty">Choose a task to see what happened, step by step.</p>
          )}
        </aside>
      </div>
      </>)}

      <Reminders client={client} visible={visible} />
    </div>
  );
}
