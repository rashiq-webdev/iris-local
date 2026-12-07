import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { MemoryHit, MemoryOverview } from "../types";
import Preferences from "./Preferences";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

function reason(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export default function Memory({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<MemoryOverview | null>(null);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MemoryHit[] | null>(null);
  const [folder, setFolder] = useState("");
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setData(await client.memory());
    } catch (error) {
      setNote(reason(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <h1>Memory</h1>
          <p className="muted">
            Notes you asked {BRAND.assistant} to keep and folders it may search. Everything stays on this PC; deleting really deletes.
          </p>
        </div>
        {data && (
          <span className="badge">
            {data.status.embed_model.startsWith("off") ? "Keyword search" : `Meaning search: ${data.status.embed_model}`}
          </span>
        )}
      </header>
      {note && <p className="muted">{note}</p>}

      <form
        className="row"
        onSubmit={async (event) => {
          event.preventDefault();
          if (!query.trim()) return;
          try {
            setHits(await client.searchMemory(query.trim()));
          } catch (error) {
            setNote(reason(error));
          }
        }}
      >
        <input className="field" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search notes and folders" />
        <button className="primary" type="submit">Search</button>
      </form>
      {hits && (
        <section className="card">
          <h2>Results</h2>
          {hits.length === 0 ? <p className="muted">Nothing matches.</p> : (
            <ul className="plain-list">
              {hits.map((hit) => (
                <li key={`${hit.kind}-${hit.id}`}>
                  <span className="muted small">{hit.where}</span>
                  <p>{hit.text.slice(0, 400)}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <div className="grid">
        <section className="card">
          <h2>Notes ({data?.status.notes ?? 0})</h2>
          {!data || data.notes.length === 0 ? (
            <p className="muted">No notes yet. Say "remember that…" in Chat.</p>
          ) : (
            <ul className="plain-list">
              {data.notes.map((item) => (
                <li key={item.id} className="note-row">
                  <div>
                    <p>{item.text}</p>
                    <span className="muted small">{item.created.slice(0, 10)}</span>
                  </div>
                  <button
                    className="danger small-button"
                    onClick={async () => {
                      if (!await confirmAsk(`Forget this note for good?\n\n${item.text}`, { title: "Forget note", action: "Forget", danger: true })) return;
                      await client.forgetNote(item.id).catch((error) => setNote(reason(error)));
                      void refresh();
                    }}
                  >
                    Forget
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card">
          <h2>Indexed folders</h2>
          {data && data.folders.length > 0 ? (
            <ul className="plain-list">
              {data.folders.map((item) => (
                <li key={item.id} className="note-row">
                  <div>
                    <p className="mono">{item.path}</p>
                    <span className="muted small">{item.files} files</span>
                  </div>
                  <button
                    className="small-button"
                    onClick={async () => {
                      if (!await confirmAsk(`Stop searching ${item.path}? Its index is deleted; your files aren't touched.`)) return;
                      await client.memoryFolder("remove", item.path).catch((error) => setNote(reason(error)));
                      void refresh();
                    }}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">None yet.</p>
          )}
          <form
            className="row"
            onSubmit={async (event) => {
              event.preventDefault();
              if (!folder.trim()) return;
              setNote("Indexing…");
              try {
                const result = await client.memoryFolder("add", folder.trim());
                setNote(`Indexed ${result.indexed?.added ?? 0} files.`);
                setFolder("");
              } catch (error) {
                setNote(reason(error));
              }
              void refresh();
            }}
          >
            <input className="field" value={folder} onChange={(event) => setFolder(event.target.value)} placeholder="C:\Users\you\Documents\Notes" />
            <button type="submit">Add folder</button>
          </form>
          <p className="fine">{BRAND.assistant}'s own data, Windows, Program Files and whole drives are never indexed.</p>
        </section>
            </div>
      <Preferences client={client} />
    </div>
  );
}
