import "./Companion.css";
import Loading from "../ui/Loading";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import {
  addCompanionRule, clearCompanionHistory, companionHistory, companionOverview, deleteCompanionMemory, removeCompanionRule,
  saveCompanionPrefs, setCompanionEnabled,
} from "../companionApi";
import type { BriefingConfig, CompanionDevice, CompanionEvent, CompanionOverview, CompanionVocabulary } from "../companionApi";
import { relative } from "../time";
import { confirmAsk } from "../ui/ask";

const LABELS: Record<string, string> = {
  development: "Developer progress", tasks: "Tasks", reminders: "Reminders", pc_health: "PC health alerts", downloads: "Downloads",
  approvals: "Approvals", notifications: "Notifications", briefing: "Briefings", monitoring: "Monitoring alerts",
  claude_codex: "Claude and Codex", pc: "PC availability",
  instant: "Instantly", hourly: "Hourly", digest: "Daily digest", important_only: "Important only",
};
const label = (id: string) => LABELS[id] ?? id;
const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

function toggle(list: string[], id: string, on: boolean) {
  return on ? [...list.filter((item) => item !== id), id] : list.filter((item) => item !== id);
}

function BriefingEditor({ name, config, sections, onChange }: {
  name: string; config: BriefingConfig; sections: string[]; onChange: (next: BriefingConfig) => void;
}) {
  return (
    <div className="cmp-inline">
      <label>
        <input type="checkbox" checked={config.enabled} aria-label={`${name} briefing`}
          onChange={(event) => onChange({ ...config, enabled: event.target.checked })} /> {name} briefing
      </label>
      <input type="time" aria-label={`${name} briefing time`} value={config.time}
        onChange={(event) => event.target.value && onChange({ ...config, time: event.target.value })} />
      <span className="cmp-checks">
        {sections.map((section) => (
          <label key={section}>
            <input type="checkbox" aria-label={`${name}: ${label(section)}`} checked={config.sections.includes(section)}
              onChange={(event) => onChange({ ...config, sections: toggle(config.sections, section, event.target.checked) })} />
            {label(section)}
          </label>
        ))}
      </span>
    </div>
  );
}

function RuleAdder({ vocabulary, onAdd }: { vocabulary: CompanionVocabulary; onAdd: (rule: { metric: string; op: string; threshold: number }) => void }) {
  const metrics = Object.entries(vocabulary.metrics);
  const [metric, setMetric] = useState(metrics[0]?.[0] ?? "");
  const info = vocabulary.metrics[metric];
  const [op, setOp] = useState("");
  const [threshold, setThreshold] = useState("");
  if (!info) return null;
  const chosenOp = info.ops.includes(op) ? op : info.ops[0];
  return (
    <div className="cmp-inline">
      <select aria-label="Monitor" value={metric} onChange={(event) => { setMetric(event.target.value); setOp(""); }}>
        {metrics.map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
      </select>
      <select aria-label="Condition" value={chosenOp} onChange={(event) => setOp(event.target.value)}>
        {info.ops.map((item) => <option key={item} value={item}>{item}</option>)}
      </select>
      <input type="number" aria-label="Threshold" placeholder={`${info.min}-${info.max}${info.unit}`} min={info.min} max={info.max}
        value={threshold} onChange={(event) => setThreshold(event.target.value)} />
      <button type="button" disabled={threshold.trim() === "" || !Number.isFinite(Number(threshold))}
        onClick={() => { onAdd({ metric, op: chosenOp, threshold: Number(threshold) }); setThreshold(""); }}>Add monitoring task</button>
    </div>
  );
}

function DeviceCard({ device, vocabulary, enabled, client, onChanged, onNote }: {
  device: CompanionDevice; vocabulary: CompanionVocabulary; enabled: boolean; client: JarvisClient;
  onChanged: () => Promise<void>; onNote: (text: string) => void;
}) {
  const prefs = device.prefs;
  const [categories, setCategories] = useState(prefs.update_categories);
  const [frequency, setFrequency] = useState(prefs.notification_frequency);
  const [morning, setMorning] = useState(prefs.briefings.morning);
  const [evening, setEvening] = useState(prefs.briefings.evening);
  const [history, setHistory] = useState<CompanionEvent[] | null>(null);
  const [historyOk, setHistoryOk] = useState(true);

  useEffect(() => {
    setCategories(prefs.update_categories);
    setFrequency(prefs.notification_frequency);
    setMorning(prefs.briefings.morning);
    setEvening(prefs.briefings.evening);
  }, [prefs]);

  async function run(work: () => Promise<unknown>, done: string) {
    try {
      await work();
      onNote(done);
      await onChanged();
    } catch (error) {
      onNote(message(error));
    }
  }

  async function loadHistory() {
    try {
      const reply = await companionHistory(client, device.id);
      setHistoryOk(reply.supported);
      setHistory(reply.events);
    } catch (error) {
      onNote(message(error));
    }
  }

  const shared = vocabulary.update_categories;
  return (
    <section className="card cmp-device" aria-label={device.name}>
      <div className="cmp-device-head">
        <h2>{device.name}</h2>
        <span className="badge">{!device.paired ? "removed device (data left on this PC)" : device.online ? "online" : "offline"}</span>
      </div>
      <p className="muted small">
        Overlay, microphone and notification access are switches on the phone itself; this PC cannot turn them on.
        {" "}Preferred name, language and sources the phone allows are changed on the phone.
      </p>
      <div className="cmp-group">
        <h3>Updates this phone gets</h3>
        <div className="cmp-checks">
          {shared.map((id) => (
            <label key={id}>
              <input type="checkbox" aria-label={label(id)} checked={categories.includes(id)} disabled={!enabled || !device.paired}
                onChange={(event) => setCategories(toggle(categories, id, event.target.checked))} />
              {label(id)}
            </label>
          ))}
        </div>
        <div className="cmp-inline">
          <label>Frequency
            <select aria-label="Notification frequency" value={frequency} disabled={!enabled || !device.paired}
              onChange={(event) => setFrequency(event.target.value)}>
              {vocabulary.frequencies.map((id) => <option key={id} value={id}>{label(id)}</option>)}
            </select>
          </label>
        </div>
      </div>
      <div className="cmp-group">
        <h3>Daily briefings</h3>
        <BriefingEditor name="Morning" config={morning} sections={vocabulary.sections} onChange={setMorning} />
        <BriefingEditor name="Evening" config={evening} sections={vocabulary.sections} onChange={setEvening} />
        <p className="muted small">
          A briefing only includes what the phone allowed as a source{prefs.authorized_sources.length
            ? ` (now: ${prefs.authorized_sources.map(label).join(", ")})` : " (none yet)"}. Spoken delivery and rewording are the phone's choice.
        </p>
        <div className="cmp-actions">
          <button type="button" disabled={!enabled || !device.paired}
            onClick={() => void run(() => saveCompanionPrefs(client, device.id, {
              update_categories: categories, notification_frequency: frequency, briefings: { morning, evening },
            }), `Saved for ${device.name}.`)}>Save for this phone</button>
        </div>
      </div>
      <div className="cmp-group">
        <h3>Monitoring tasks</h3>
        {device.rules.length === 0 ? <p className="muted small">None.</p> : (
          <ul className="cmp-list">
            {device.rules.map((rule) => (
              <li key={rule.id}>
                <span>{rule.name}{rule.enabled ? "" : " (off)"}</span>
                <button type="button" className="small-button"
                  onClick={() => void run(() => removeCompanionRule(client, device.id, rule.id), "Removed.")}>Remove</button>
              </li>
            ))}
          </ul>
        )}
        {enabled && device.paired && (
          <RuleAdder vocabulary={vocabulary}
            onAdd={(rule) => void run(() => addCompanionRule(client, device.id, rule), "Monitoring task added.")} />
        )}
      </div>
      <div className="cmp-group">
        <h3>Notification history</h3>
        <div className="cmp-actions">
          <button type="button" onClick={() => void loadHistory()}>Show history</button>
          <button type="button" className="danger" onClick={async () => {
            if (!(await confirmAsk(`Clear the Companion history for ${device.name}?`, { action: "Clear", danger: true }))) return;
            await run(async () => { const r = await clearCompanionHistory(client, device.id); if (r.supported) setHistory([]); }, "History cleared.");
          }}>Clear history</button>
        </div>
        {!historyOk && <p className="muted small">The event history isn't available in this build yet.</p>}
        {historyOk && history && (history.length === 0 ? <p className="muted small">Nothing here.</p> : (
          <ul className="cmp-list">
            {history.slice(0, 20).map((event, index) => (
              <li key={event.id ?? index}>
                <span><strong>{event.title || label(event.category ?? "")}</strong>
                  {event.private ? " (private)" : event.body ? ` · ${event.body.slice(0, 120)}` : ""}</span>
                {event.time !== undefined && <span className="muted small">{typeof event.time === "number" ? relative(event.time) : event.time}</span>}
              </li>
            ))}
          </ul>
        ))}
      </div>
      <div className="cmp-group">
        <h3>Personal data on this PC</h3>
        <p className="muted small">{device.memory_count} remembered {device.memory_count === 1 ? "preference" : "preferences"}.</p>
        <div className="cmp-actions">
          <button type="button" className="danger" disabled={device.memory_count === 0} onClick={async () => {
            if (await confirmAsk(`Forget everything the Companion remembers for ${device.name}?`, { action: "Forget memory", danger: true }))
              await run(() => deleteCompanionMemory(client, device.id, "all"), "Memory cleared.");
          }}>Clear memory</button>
          <button type="button" className="danger" disabled={!device.stored} onClick={async () => {
            if (await confirmAsk(`Delete all Companion preferences, memory and monitoring tasks for ${device.name}?`, { action: "Delete everything", danger: true }))
              await run(() => deleteCompanionMemory(client, device.id, "everything"), "Everything deleted.");
          }}>Delete everything</button>
        </div>
      </div>
    </section>
  );
}

/** Jarvis Companion on this PC (docs/companion/PERSONALIZATION.md): the on/off switch, and each paired phone's shared
 *  preferences. Overlay, microphone and notification permissions are the phone user's own switches. */
export default function Companion({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<CompanionOverview | null>(null);
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setData(await companionOverview(client));
    } catch (error) {
      setNote(message(error));
    }
  }

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function flip(on: boolean) {
    try {
      await setCompanionEnabled(client, on);
      setNote(on ? "Companion is on." : "Companion is off. Nothing new is stored or generated.");
      await refresh();
    } catch (error) {
      setNote(message(error));
    }
  }

  return (
    <div className="cmp-page">
      <header className="cmp-head">
        <div>
          <h1>Companion</h1>
          <p>
            The optional floating assistant on your paired phones. It is off until you turn it on here. Everything below is
            stored on this PC only.
          </p>
        </div>
        <label className="cmp-switch">
          <input type="checkbox" role="switch" aria-label="Companion feature" checked={!!data?.enabled} disabled={!data}
            onChange={(event) => void flip(event.target.checked)} />
          {data?.enabled ? "On" : "Off"}
        </label>
      </header>
      <p className="cmp-phone-note">
        The person holding the phone controls the overlay, microphone and notification permissions in Android. This PC can
        only set which updates are shared, briefing times and monitoring tasks.
      </p>
      {note && <p className="muted small" role="status">{note}</p>}
      {!data ? <Loading /> : data.devices.length === 0 ? (
        <p className="muted">No phone is paired yet. Pair one in My devices.</p>
      ) : data.devices.map((device) => (
        <DeviceCard key={device.id} device={device} vocabulary={data.vocabulary} enabled={data.enabled} client={client}
          onChanged={refresh} onNote={setNote} />
      ))}
    </div>
  );
}
