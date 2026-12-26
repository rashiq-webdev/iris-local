import { useEffect, useId, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import { formatFileSize } from "../format";
import type { FileShare } from "../types";
import { relative } from "../time";
import { confirmAsk } from "../ui/ask";
import "./FilePanes.css";

type Listing = Awaited<ReturnType<JarvisClient["listFiles"]>>;
type Entry = Listing["items"][number];
const EMPTY: Entry[] = [];
const errorMessage = (error: unknown) => error instanceof Error ? error.message : String(error);

interface BrowserProps {
  client: JarvisClient;
  share: FileShare;
  label: string;
  revision: number;
  refresh: () => void;
  busy: boolean;
  run: (operation: () => Promise<void>) => void;
}

function Browser({ client, share, label, revision, refresh, busy, run }: BrowserProps) {
  const [parts, setParts] = useState<string[]>([]);
  const [listing, setListing] = useState<{ path: string; revision: number; items: Entry[] }>();
  const [error, setError] = useState("");
  const [active, setActive] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const list = useRef<HTMLDivElement>(null);
  const id = useId();
  const path = parts.join("/");
  const entries = share.available && listing?.path === path && listing.revision === revision ? listing.items : EMPTY;

  useEffect(() => {
    let current = true;
    setError("");
    setActive(0);
    setSelected([]);
    if (share.available) {
      void client.listFiles(share.id, path).then(({ items }) => {
        if (current) setListing({ path, revision, items: items.filter((entry) => !entry.hidden) });
      }).catch((failure: unknown) => {
        if (current) setError(errorMessage(failure));
      });
    }
    return () => { current = false; };
  }, [client, share.id, share.available, path, revision]);

  function navigate(next: string[]) {
    setListing(undefined);
    setParts(next);
    list.current?.focus();
  }

  function toggle(name: string) {
    setSelected((previous) => previous.includes(name)
      ? previous.filter((item) => item !== name)
      : [...previous, name]);
  }

  function remove() {
    run(async () => {
      const names = selected.join("\n");
      const folder = [share.name, ...parts].join("/");
      if (!await confirmAsk(`Move these items from ${folder} to the Recycle Bin?\n${names}`,
        { title: "Delete selected items", action: "Delete", danger: true })) return;
      try {
        for (const name of selected) await client.deleteFile(share.id, [...parts, name].join("/"));
      } finally {
        refresh();
      }
    });
  }

  return (
    <>
      <nav aria-label={`${label} path`} className="row wrap">
        {[share.name, ...parts].map((name, index) => (
          <button key={index} type="button" disabled={busy || index === parts.length}
            aria-current={index === parts.length ? "location" : undefined}
            onClick={() => navigate(parts.slice(0, index))}>{name}</button>
        ))}
      </nav>
      <div className="file-pane-columns" aria-hidden="true">
        <span>Name</span><span>Size</span><span>Modified</span>
      </div>
      <div ref={list} role="listbox" tabIndex={0} aria-label={`${label} files`} aria-multiselectable="true"
        aria-activedescendant={entries[active] ? `${id}-${active}` : undefined}
        onKeyDown={(event) => {
          const entry = entries[active];
          switch (event.key) {
            case "ArrowDown":
            case "ArrowUp": {
              event.preventDefault();
              if (!entries.length) return;
              const step = event.key === "ArrowDown" ? 1 : -1;
              const next = Math.max(0, Math.min(entries.length - 1, active + step));
              setActive(next);
              document.getElementById(`${id}-${next}`)?.scrollIntoView?.({ block: "nearest" });
              break;
            }
            case "Enter":
              if (!busy && entry?.dir === true) navigate([...parts, entry.name]);
              break;
            case "Backspace":
              event.preventDefault();
              if (!busy && parts.length) navigate(parts.slice(0, -1));
              break;
            case " ":
              event.preventDefault();
              if (!busy && entry) toggle(entry.name);
              break;
          }
        }}>
        {entries.map((entry, index) => (
          <div key={entry.name} id={`${id}-${index}`} role="option" className="file-pane-columns"
            aria-selected={selected.includes(entry.name)} data-active={index === active}
            onClick={() => {
              list.current?.focus();
              setActive(index);
              if (!busy) toggle(entry.name);
            }}
            onDoubleClick={() => { if (!busy && entry.dir === true) navigate([...parts, entry.name]); }}>
            <span>{entry.name}{entry.dir === true ? "/" : ""}</span>
            <span>{entry.dir === true ? "-" : formatFileSize(entry.size)}</span>
            <span>{relative(entry.modified)}</span>
          </div>
        ))}
      </div>
      <p role="status" className="muted small">
        {!share.available ? "Folder unavailable." : error ||
          (listing?.revision !== revision || listing.path !== path ? "Loading..." :
            entries.length === 0 ? "Empty folder." : `${selected.length} selected`)}
      </p>
      {share.write && share.available && (
        <div className="row wrap">
          <label>
            Upload files
            <input type="file" multiple disabled={busy || Boolean(error) || listing?.revision !== revision}
              onChange={(event) => {
                const files = Array.from(event.currentTarget.files ?? []);
                event.currentTarget.value = "";
                if (!files.length) return;
                run(async () => {
                  try {
                    for (const file of files) await client.uploadFile(share.id, path, file);
                  } finally {
                    refresh();
                  }
                });
              }} />
          </label>
          <button className="danger" type="button" disabled={busy || entries.length === 0 || selected.length === 0}
            onClick={remove}>Delete selected</button>
        </div>
      )}
    </>
  );
}

export default function FilePanes({ client, shares, refreshHistory }: {
  client: JarvisClient;
  shares: FileShare[];
  refreshHistory: () => Promise<unknown>;
}) {
  const [locations, setLocations] = useState<Record<string, string>>({});
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);

  function refresh() {
    setRevision((previous) => previous + 1);
    void refreshHistory();
  }

  function run(operation: () => Promise<void>) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    void operation().catch((failure: unknown) => setError(errorMessage(failure))).finally(() => {
      pending.current = false;
      setBusy(false);
    });
  }

  // The shared-files API has no copy, move, or remote-device listing operation.
  // Upload targets the open folder and asks the server to rename on conflicts.
  return (
    <div className="file-panes">
      {error && <p className="file-panes-error" role="alert">{error}</p>}
      {["Left", "Right"].map((label, index) => {
        const share = shares.find(({ id }) => id === locations[label]) ?? shares[index] ?? shares[0];
        return (
          <section key={label} className="card file-pane" aria-label={`${label} pane`}>
            <label>
              {`${label} shared folder`}
              <select value={share?.id ?? ""} disabled={busy || shares.length === 0}
                onChange={(event) => setLocations({ ...locations, [label]: event.target.value })}>
                {shares.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label>
            {share ? <Browser key={share.id} {...{ client, share, label, revision, refresh, busy, run }} /> :
              <p className="muted">Nothing shared yet.</p>}
          </section>
        );
      })}
    </div>
  );
}
