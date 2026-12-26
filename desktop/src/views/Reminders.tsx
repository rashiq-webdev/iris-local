import { useEffect, useId, useState } from "react";
import Loading from "../ui/Loading";
import type { JarvisClient } from "../api";
import type { RemindersOverview } from "../types";
import { BRAND } from "../branding";

const REPEATS: Record<string, string> = {
  none: "Once", daily: "Every day", weekdays: "Every weekday", weekly: "Every week", monthly: "Every month",
};

/** "25 Dec 2026, 6:00 pm" instead of the stored 2026-12-25T18:00:00 (the stored text when it is not a date). */
export function dueText(due: string): string {
  const date = new Date(due);
  return Number.isNaN(date.getTime()) ? due.replace("T", " ").slice(0, 16) : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}
const WATCHES: Record<string, string> = {
  battery_below: "Battery below",
  disk_below: "Disk space below (GB)",
  url_down: "Local site down",
  process_exit: "Process exits",
  claude_recovers: "Claude back online",
};

export default function Reminders({ client, visible }: { client: JarvisClient; visible: boolean }) {
  const [data, setData] = useState<RemindersOverview | null>(null);
  const [when, setWhen] = useState("");
  const [message, setMessage] = useState("");
  const [repeat, setRepeat] = useState("none");
  const [note, setNote] = useState("");
  const [added, setAdded] = useState("");
  const [adding, setAdding] = useState(false);
  const whenId = useId();
  const messageId = useId();

  async function refresh() {
    try {
      setData(await client.reminders());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    if (visible) void refresh();
  }, [visible]);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
    void refresh();
  }

  const upcoming = (data?.reminders ?? []).filter((item) => !item.delivered || item.repeat !== "none");

  return (
    <div className="grid">
      <section className="card">
        <h2>Reminders</h2>
        <form
          className="reminder-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (!when.trim() || !message.trim() || adding) return;
            const text = message.trim();
            setAdding(true);
            setAdded("");
            void act(async () => {
              await client.addReminder(when.trim(), text, repeat);
              setMessage("");
              setWhen("");
              setAdded(`Reminder added: ${text}`);
            }).finally(() => setAdding(false));
          }}
        >
          <label className="reminder-label" htmlFor={messageId}>Remind me to</label>
          <input id={messageId} className="field" value={message} onChange={(event) => setMessage(event.target.value)} placeholder="call home" maxLength={300} />
          <label className="reminder-label" htmlFor={whenId}>When</label>
          <input id={whenId} className="field" value={when} onChange={(event) => setWhen(event.target.value)} placeholder="6 pm, tomorrow 9am, in 20 minutes" />
          <div className="row">
            <select value={repeat} onChange={(event) => setRepeat(event.target.value)} aria-label="How often">
              {Object.entries(REPEATS).map(([item, label]) => <option key={item} value={item}>{label}</option>)}
            </select>
            <button className="primary" type="submit" disabled={!when.trim() || !message.trim() || adding}>
              {adding ? "Adding…" : "Add reminder"}
            </button>
          </div>
        </form>
        {note && <p className="error" role="alert">{note}</p>}
        {added && !note && <p className="reminder-added" role="status">{added}</p>}
        {data === null ? (note ? null : <Loading lines={2} />) : upcoming.length === 0 ? (
          <p className="muted">No reminders yet. Add one here, or tell {BRAND.assistant}: "remind me at 6 pm to call home".</p>
        ) : (
          <ul className="plain-list">
            {upcoming.map((item) => (
              <li key={item.id} className="note-row">
                <div>
                  <p className={item.paused ? "muted" : ""}>{item.message}</p>
                  <span className="muted small">
                    {dueText(item.due)} {item.repeat !== "none" && `· ${(REPEATS[item.repeat] ?? item.repeat).toLowerCase()}`} {item.paused && "· paused"}
                  </span>
                </div>
                <div className="row">
                  <button className="small-button" onClick={() => void act(() => client.reminderAction(item.id, item.paused ? "resume" : "pause"))}>
                    {item.paused ? "Resume" : "Pause"}
                  </button>
                  <button className="small-button danger" onClick={() => void act(() => client.reminderAction(item.id, "delete"))}>Delete</button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>Watches</h2>
        <p className="muted small">{BRAND.assistant} keeps an eye on something and tells you when it happens.</p>
        {(data?.watches ?? []).length === 0 ? (
          <p className="muted">Nothing is being watched. Tell {BRAND.assistant}: "tell me when the battery is below 20%".</p>
        ) : (
          <ul className="plain-list">
            {data!.watches.map((watch) => (
              <li key={watch.id} className="note-row">
                <div>
                  <p>{WATCHES[watch.kind] ?? watch.kind} {watch.threshold ? watch.threshold : ""}</p>
                  {watch.target && <span className="muted small mono">{watch.target}</span>}
                </div>
                <button className="small-button danger" onClick={() => void act(() => client.deleteWatch(watch.id))}>Delete</button>
              </li>
            ))}
          </ul>
        )}
        <h2 className="spaced">Recent notifications</h2>
        {(data?.notifications ?? []).length === 0 ? <p className="muted">None yet.</p> : (
          <ol className="timeline">
            {data!.notifications.slice(0, 15).map((item, index) => (
              <li key={index}>
                <span className="muted small">{item.at.slice(5, 16).replace("T", " ")}</span> {item.message}
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
