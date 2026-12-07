import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import { BRAND } from "../branding";

/** The short "remember that X is Y" preferences (kept separately from notes; credentials are refused). */
export default function Preferences({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<{ enabled: boolean; items: Record<string, string> } | null>(null);
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setData(await client.preferences());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function act(action: () => Promise<unknown>) {
    try {
      await action();
      setNote("");
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
    void refresh();
  }

  const items = Object.entries(data?.items ?? {});

  return (
    <section className="card">
      <div className="row spread">
        <h2>Preferences</h2>
        <label className="toggle">
          <input type="checkbox" checked={data?.enabled ?? true} onChange={(event) => void act(() => client.preferencesEnabled(event.target.checked))} />
          {BRAND.assistant} may use these
        </label>
      </div>
      {note && <p className="error">{note}</p>}
      {items.length === 0 ? <p className="muted">{data?.enabled === false ? "Turned off." : "None saved."}</p> : (
        <ul className="plain-list">
          {items.map(([key, text]) => (
            <li key={key} className="note-row">
              <div>
                <span className="muted small">{key}</span>
                <p>{text}</p>
              </div>
              <button className="small-button danger" onClick={() => void act(() => client.forgetPreference(key))}>Forget</button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="row"
        onSubmit={(event) => {
          event.preventDefault();
          if (!name.trim() || !value.trim()) return;
          void act(async () => {
            await client.setPreference(name.trim(), value.trim());
            setName("");
            setValue("");
          });
        }}
      >
        <input className="field" value={name} onChange={(event) => setName(event.target.value)} placeholder="Preference, e.g. preferred editor" maxLength={100} />
        <input className="field" value={value} onChange={(event) => setValue(event.target.value)} placeholder="Value" maxLength={1000} />
        <button type="submit">Save</button>
      </form>
    </section>
  );
}
