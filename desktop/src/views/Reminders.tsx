import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { RemindersOverview } from "../types";

const REPEATS = ["none", "daily", "weekdays", "weekly", "monthly"];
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
            if (!when.trim() || !message.trim()) return;
            void act(async () => {
              await client.addReminder(when.trim(), message.trim(), repeat);
              setMessage("");
              setWhen("");
            });
          }}
        >
          <input className="field" value={when} onChange={(event) => setWhen(event.target.value)} placeholder="When: 6 pm, tomorrow 9am, in 20 minutes" />
          <input className="field" value={message} onChange={(event) => setMessage(event.target.value)} placeholder="Remind me to…" maxLength={300} />
          <div className="row">
            <select value={repeat} onChange={(event) => setRepeat(event.target.value)} aria-label="Repeat">
              {REPEATS.map((item) => (
                <option key={item} value={item}>{item === "none" ? "Once" : item}</option>
              ))}
            </select>
            <button className="primary" type="submit" disabled={!when.trim() || !message.trim()}>Add reminder</button>
          </div>
        </form>
        {note && <p className="error">{note}</p>}
        {upcoming.length === 0 ? <p className="muted">No reminders.</p> : (
          <ul className="plain-list">
            {upcoming.map((item) => (
              <li key={item.id} className="note-row">
                <div>
                  <p className={item.paused ? "muted" : ""}>{item.message}</p>
                  <span className="muted small">
                    {item.due.replace("T", " ").slice(0, 16)} {item.repeat !== "none" && `· ${item.repeat}`} {item.paused && "· paused"}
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
        {(data?.watches ?? []).length === 0 ? (
          <p className="muted">None. Ask in Chat: "tell me when the battery is below 20%".</p>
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
