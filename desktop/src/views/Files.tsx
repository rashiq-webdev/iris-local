import "./Files.css";
import { useEffect, useState } from "react";
import Loading from "../ui/Loading";
import RefreshButton from "../ui/RefreshButton";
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

// What is still missing after a folder is shared: the phone's own switch (the server's label for files.read).
const NEXT = "Next: in My devices, turn on \u201cBrowse and download shared PC files\u201d for your phone.";

/** Shared folders for your phone (Jarvis Connect C5): only what you share here is reachable, read-only unless you
 *  make it writable. A device also needs its own "Browse and download" / "Upload, rename and delete" switches in
 *  My devices. */
export default function Files({ client }: { client: JarvisClient }) {
  const [data, setData] = useState<FileShares | null>(null);
  const [path, setPath] = useState("");
  const [note, setNote] = useState("");
  const [failed, setFailed] = useState(false);

  async function refresh() {
    try {
      setData(await client.fileShares());
      return true;
    } catch (error) {
      setFailed(true);
      setNote(error instanceof Error ? error.message : String(error));
      return false;
    }
  }

  async function change(body: Record<string, unknown>, done: string) {
    try {
      const result = await client.changeShares(body);
      setData((current) => (current ? { ...current, shares: result.shares } : current));
      setFailed(false);
      setNote(done);
    } catch (error) {
      setFailed(true);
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
          <p className="muted">Folders on this PC that your phone can open. Nothing is shared until you choose it here.</p>
        </div>
        <RefreshButton onRefresh={() => { setNote(""); return refresh(); }} />
      </header>

      <section className="card files-share-card">
        <h2>Share a folder</h2>
        <p className="files-lead">Press a folder to share it with your phone. It starts read-only: the phone can look and download, not change.</p>
        <div className="row wrap files-quick">
          {QUICK.map((item) => (
            <button key={item.label}
              onClick={() => void change({ op: "add", path: item.path, name: item.label }, `${item.label} is shared (read-only). ${NEXT}`)}>
              Share {item.label}
            </button>
          ))}
        </div>
        <form
          className="files-other"
          onSubmit={(event) => {
            event.preventDefault();
            const folder = path.trim().replace(/^"(.*)"$/, "$1");  // Windows' "Copy as path" adds quotes
            if (folder) void change({ op: "add", path: folder }, `Shared (read-only). ${NEXT}`).then(() => setPath(""));
          }}
        >
          <label htmlFor="files-other-path">Another folder</label>
          <div className="row files-share">
            <input id="files-other-path" className="field" value={path} onChange={(event) => setPath(event.target.value)}
              placeholder="C:\Users\you\Pictures\Phone" aria-describedby="files-other-hint" />
            <button type="submit" disabled={!path.trim()}>Share</button>
          </div>
          <span id="files-other-hint" className="muted small">In File Explorer, right-click the folder, choose Copy as path, and paste it here.</span>
        </form>
        {note && <p className={failed ? "files-note error" : "files-note"} role={failed ? "alert" : "status"}>{note}</p>}
        <p className="muted small">
          You can share a whole drive or your user folder. Private places always stay hidden: Windows and program
          folders, app data (browsers, sign-ins, {BRAND.assistant}'s own data), other Windows accounts, files and folders starting
          with a dot (.ssh, .env…) and saved keys. A secret saved in an ordinary folder is shared like any other file.
          Deleting from the phone moves things to the Recycle Bin.
        </p>
      </section>

      <section className="card">
        <h2>Shared folders</h2>
        {!data ? <Loading lines={2} /> : data.shares.length === 0 ? <p className="muted">Nothing is shared yet. Choose a folder above.</p> : (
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

      {data && data.shares.length > 0 && <FilePanes client={client} shares={data.shares} refreshHistory={refresh} />}

      {data && (data.shares.length > 0 || data.history.length > 0) && <section className="card">
        <h2>Transfers</h2>
        {data.history.length === 0 ? <p className="muted">No transfers yet. Files your phone sends or takes are listed here.</p> : (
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
      </section>}
    </div>
  );
}
