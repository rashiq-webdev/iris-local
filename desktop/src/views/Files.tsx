import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { FileShares } from "../types";
import { relative } from "../time";
import { confirmAsk } from "../ui/ask";
import FilePanes from "./FilePanes";
import { BRAND } from "../branding";

const QUICK: { label: string; path: string }[] = [
  { label: "Downloads", path: "known:downloads" }, { label: "Pictures", path: "known:pictures" },
  { label: "Documents", path: "known:documents" }, { label: "Desktop", path: "known:desktop" },
  { label: "This PC (C:)", path: "C:\\" },  // the whole drive; private places stay hidden (2026-12-02)
];

/** Shared folders for your phone (Jarvis Connect C5): only what you share here is reachable, read-only unless you
 *  make it writable. A device also needs its own "Browse and download" / "Upload, rename and delete" switches in
 *  My devices. */
export default function Files({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<FileShares | null>(null);
  const [path, setPath] = useState("");
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setData(await client.fileShares());
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  async function change(body: Record<string, unknown>, done: string) {
    try {
      const result = await client.changeShares(body);
      setData((current) => (current ? { ...current, shares: result.shares } : current));
      setNote(done);
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  return (
    <div className="page dev-sub">
      <header className="topbar">
        <div>
          <h1>Files</h1>
          <p className="muted">
            Folders your phone can reach. Nothing is shared until you add it here; each device also needs its file
            permissions in My devices. Deleting from the phone moves things to the Recycle Bin.
          </p>
        </div>
        <button onClick={() => void refresh()}>Refresh</button>
      </header>
      {note && <p className="muted small">{note}</p>}

      <section className="card">
        <h2>Share a folder</h2>
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            if (path.trim()) void change({ op: "add", path: path.trim() }, "Shared.").then(() => setPath(""));
          }}
        >
          <input className="field" value={path} onChange={(event) => setPath(event.target.value)}
            placeholder="C:\Users\you\Pictures\Phone" aria-label="Folder to share" />
          <button type="submit" disabled={!path.trim()}>Share</button>
        </form>
        <div className="row wrap">
          {QUICK.map((item) => (
            <button key={item.label} className="small-button"
              onClick={() => void change({ op: "add", path: item.path, name: item.label }, `${item.label} shared (read-only).`)}>
              Share {item.label}
            </button>
          ))}
        </div>
        <p className="muted small">
          You can share a whole drive or your user folder. Private places always stay hidden: Windows and program
          folders, app data (browsers, sign-ins, {BRAND.assistant}'s own data), other Windows accounts, files and folders starting
          with a dot (.ssh, .env…) and saved keys. A secret saved in an ordinary folder is shared like any other file.
        </p>
      </section>

      <section className="card">
        <h2>Shared folders</h2>
        {!data ? <p className="muted">Loading…</p> : data.shares.length === 0 ? <p className="muted">Nothing shared yet.</p> : (
          <ul className="plain-list">
            {data.shares.map((share) => (
              <li key={share.id} className="note-row">
                <div>
                  <p>{share.name} {!share.available && <span className="badge">not available</span>}</p>
                  <span className="muted small mono">{share.path}</span>
                </div>
                <div className="row wrap">
                  <label className="toggle">
                    <input type="checkbox" checked={share.write}
                      onChange={async (event) => {
                        // Read the new value BEFORE any await: once the handler has returned, React puts a controlled
                        // checkbox back to its old state, so reading it afterwards gave the old value and turning a
                        // switch ON saved OFF (found 2026-12-04).
                        const on = event.target.checked;
                        if (on && !await confirmAsk(`Let devices with upload permission add, rename and delete in ${share.name}?`)) return;
                        void change({ op: "update", id: share.id, write: on }, "Saved.");
                      }} /> Writable
                  </label>
                  <label className="toggle" title="Where files shared from the phone land">
                    <input type="radio" name="inbox" checked={share.inbox} disabled={!share.write}
                      onChange={() => void change({ op: "update", id: share.id, inbox: true }, "Phone inbox set.")} /> Phone inbox
                  </label>
                  <button className="danger small-button"
                    onClick={async () => { if (await confirmAsk(`Stop sharing ${share.name}?`, { title: "Stop sharing", action: "Stop sharing", danger: true })) void change({ op: "remove", id: share.id }, "No longer shared."); }}>
                    Stop sharing
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {data && <FilePanes client={client} shares={data.shares} refreshHistory={refresh} />}

      <section className="card">
        <h2>Transfers</h2>
        {!data || data.history.length === 0 ? <p className="muted">No transfers yet.</p> : (
          <ul className="plain-list">
            {data.history.map((item, index) => (
              <li key={index} className="note-row">
                <div>
                  <p className="mono small">{item.path}</p>
                  <span className="muted small">
                    {item.kind}{item.size ? ` · ${(item.size / 1024 / 1024).toFixed(item.size > 10_485_760 ? 0 : 2)} MB` : ""} · {item.outcome} · {relative(Date.parse(item.time) / 1000)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
