import "./OtherPcs.css";
import { useEffect, useRef, useState } from "react";
import type { IrisClient, PcPicture, PhoneWatch } from "../api";
import type { OtherPc, OtherPcInfo, OtherPcItem, OtherPcLook, OtherPcShare } from "../types";
import { BRAND } from "../branding";
import Loading from "../ui/Loading";
import { confirmAsk, promptAsk } from "../ui/ask";

function words(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function sizeText(bytes: number) {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return bytes >= 1024 ? `${Math.round(bytes / 1024)} KB` : `${bytes} B`;
}

/** Your other PCs (Iris Connect, PC to PC): see and control their screen, copy files and copied text. The other PC decides
 *  what this one may do, in its own My devices. */
export default function OtherPcs({ client }: { client: IrisClient }) {
  const [pcs, setPcs] = useState<OtherPc[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [note, setNote] = useState("");
  const [watching, setWatching] = useState<OtherPc | null>(null);

  async function refresh() {
    try {
      const saved = (await client.otherPcs()).pcs;
      setPcs(saved);
      if (!saved.length) setAdding(true);
    } catch (error) {
      setPcs((current) => current ?? []);
      setNote(words(error));
    }
  }

  useEffect(() => { void refresh(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  if (watching) return <PcScreen client={client} pc={watching} onDone={(why) => { setWatching(null); setNote(why); }} />;

  return (
    <div className="pcs">
      <div className="dev-spread">
        <p className="dev-lead">Use another PC of yours from this one: see its screen, control it, and copy files or text. It needs{" "}
          {BRAND.assistant} too.</p>
        {!adding && <button type="button" className="primary dev-action" onClick={() => { setNote(""); setAdding(true); }}>Connect another PC</button>}
      </div>
      {note && <p className="dev-note" role="status">{note}</p>}
      {pcs === null ? <Loading /> : pcs.length > 0 && (
        <div className="pcs-list">
          {pcs.map((pc) => (
            <PcCard key={pc.id} pc={pc} client={client} onWatch={() => { setNote(""); setWatching(pc); }}
              onChanged={(text) => { setNote(text); void refresh(); }} />
          ))}
        </div>
      )}
      {adding && (
        <ConnectPc client={client} canCancel={!!pcs?.length} onCancel={() => setAdding(false)}
          onPaired={(pc) => {
            setAdding(false);
            setNote(`Connected to ${pc.name}. Now, on that PC, open My devices, choose this PC and switch on what it may do. Until then it can do almost nothing.`);
            void refresh();
          }} />
      )}
    </div>
  );
}

/** Address, then compare the check code and type the six digits. */
function ConnectPc({ client, canCancel, onCancel, onPaired }: {
  client: IrisClient; canCancel: boolean; onCancel: () => void; onPaired: (pc: OtherPc) => void;
}) {
  const [address, setAddress] = useState("");
  const [seen, setSeen] = useState<OtherPcLook | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [found, setFound] = useState<{ address: string; saved: boolean }[] | null>(null);

  async function run(what: string, job: () => Promise<void>) {
    if (busy) return;
    setBusy(what);
    setError("");
    try { await job(); } catch (problem) { setError(words(problem)); } finally { setBusy(""); }
  }

  const look = (where: string) => run("look", async () => {
    setAddress(where);
    setSeen(await client.lookAtPc(where.trim()));
  });

  return (
    <section className="dev-panel" aria-label="Connect another PC">
      <div className="dev-spread">
        <h2>Connect another PC</h2>
        {(canCancel || seen) && (
          <button type="button" onClick={() => { if (seen) { setSeen(null); setCode(""); setError(""); } else onCancel(); }}>{seen ? "Back" : "Cancel"}</button>
        )}
      </div>
      {!seen ? (
        <form className="pcs-form" onSubmit={(event) => { event.preventDefault(); if (address.trim()) void look(address); }}>
          <p className="dev-caption">On the other PC, open {BRAND.assistant}, go to My devices, then Pair, and press Pair a new device. It shows an
            address and a 6-digit code. At home, also turn on Local network connection there, in Privacy &amp; network.</p>
          <label>Address of the other PC
            <input className="field" value={address} onChange={(event) => setAddress(event.target.value)} maxLength={300} spellCheck={false}
              autoComplete="off" placeholder="192.168.1.20:8766 or study-pc.example.ts.net" />
          </label>
          <div className="pcs-buttons">
            <button type="submit" className="primary" disabled={!address.trim() || !!busy}>{busy === "look" ? "Looking…" : "Next"}</button>
            <button type="button" disabled={!!busy} onClick={() => void run("find", async () => setFound((await client.findPcs()).found))}>
              {busy === "find" ? "Searching…" : "Find on my network"}</button>
          </div>
          {found && (found.length === 0
            ? <p className="dev-caption" role="status">No other PC was found. Type the address instead.</p>
            : <ul className="pcs-found" aria-label="Found on your network">
                {found.map((item) => (
                  <li key={item.address}><button type="button" disabled={item.saved || !!busy} onClick={() => void look(item.address)}>
                    {item.address}{item.saved ? " (already connected)" : ""}</button></li>
                ))}
              </ul>)}
        </form>
      ) : (
        <form className="pcs-form" onSubmit={(event) => {
          event.preventDefault();
          void run("pair", async () => {
            const { pc } = await client.pairWithPc({ address: seen.address, code, name: name.trim(), fingerprint: seen.fingerprint });
            onPaired(pc);
          });
        }}>
          {seen.compare && (
            <div>
              <p>Compare this check code with the one on the other PC, under its 6-digit code:</p>
              <p className="pcs-check" aria-label="Check code">{seen.check_code}</p>
              <p className="dev-caption">If they differ, stop. Another computer may be pretending to be yours.</p>
            </div>
          )}
          <label>6-digit code from the other PC
            <input className="field pcs-code" value={code} inputMode="numeric" autoComplete="off" maxLength={7}
              onChange={(event) => setCode(event.target.value.replace(/[^\d ]/g, ""))} />
          </label>
          <label>Name for it (optional)
            <input className="field" value={name} maxLength={60} placeholder="Study PC" onChange={(event) => setName(event.target.value)} />
          </label>
          <div><button type="submit" className="primary" disabled={code.replace(/\D/g, "").length !== 6 || !!busy}>
            {busy === "pair" ? "Connecting…" : seen.compare ? "The codes match, connect" : "Connect"}</button></div>
        </form>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

function PcCard({ pc, client, onWatch, onChanged }: { pc: OtherPc; client: IrisClient; onWatch: () => void; onChanged: (note: string) => void }) {
  const [info, setInfo] = useState<OtherPcInfo | null>(null);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [showFiles, setShowFiles] = useState(false);
  const alive = useRef(true);

  async function check() {
    try {
      const next = await client.otherPcInfo(pc.id);
      if (alive.current) { setInfo(next); setProblem(""); }
    } catch (error) {
      if (alive.current) setProblem(words(error));  // what it allowed stays known: one missed answer must not close Files during a copy
    }
  }

  useEffect(() => {
    alive.current = true;
    void check();
    const timer = window.setInterval(() => { if (!document.hidden) void check(); }, 15000);  // the owner may be switching abilities on there now
    return () => { alive.current = false; window.clearInterval(timer); };
  }, [client, pc.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function copyText(action: "take" | "send") {
    setBusy(true);
    try {
      const { length } = await client.otherPcClipboard(pc.id, action);
      setNote(`${length} characters copied ${action === "take" ? "to this PC" : `to ${pc.name}`}. Paste them there.`);
    } catch (error) {
      setNote(words(error));
    }
    setBusy(false);
  }

  async function rename() {
    const name = await promptAsk("A new name for this PC", { title: "Rename", action: "Rename", initial: pc.name });
    if (!name || name === pc.name) return;
    try { await client.renameOtherPc(pc.id, name); onChanged("Renamed."); } catch (error) { setNote(words(error)); }
  }

  async function remove() {
    if (!await confirmAsk(`Disconnect ${pc.name}? To use it again you will need a new code from it.`, { title: "Remove this PC?", action: "Remove", danger: true })) return;
    setBusy(true);
    try {
      const { told } = await client.removeOtherPc(pc.id);
      onChanged(told ? `${pc.name} was removed.` : `${pc.name} was removed here, but it didn't answer. On that PC, remove this one in My devices too.`);
    } catch (error) {
      setNote(words(error));
      setBusy(false);
    }
  }

  const online = !!info && !problem;
  const may = (key: string) => !!info?.grants.includes(key);
  const missing = info ? [["screen.view", "see its screen"], ["screen.input", "control it"], ["files.read", "open its files"], ["clipboard", "share copied text"]]
    .filter(([key]) => !may(key)).map(([, label]) => label) : [];

  return (
    <section className="dev-panel pcs-card" aria-label={pc.name}>
      <div className="pcs-head">
        <h3>{pc.name}</h3>
        <span className={online ? "pcs-state on" : "pcs-state"}>
          {online ? `online · ${info.way === "home" ? "home network" : "Tailscale"} · ${info.ms} ms` : problem ? "not connected" : "checking…"}
        </span>
      </div>
      {problem && <p className="dev-caption">{problem}</p>}
      {online && missing.length > 0 && (
        <p className="dev-caption">Not allowed yet: {missing.join(", ")}. On {pc.name}, open My devices, choose this PC and switch it on.</p>
      )}
      <div className="pcs-buttons">
        <button type="button" className="primary" disabled={!online || !may("screen.view")} onClick={onWatch}>{may("screen.input") ? "See and control" : "See its screen"}</button>
        <button type="button" disabled={(!online && !showFiles) || !may("files.read")} aria-expanded={showFiles} onClick={() => setShowFiles(!showFiles)}>Files</button>
        <button type="button" disabled={!online || !may("clipboard") || busy} onClick={() => void copyText("take")}>Get its copied text</button>
        <button type="button" disabled={!online || !may("clipboard") || busy} onClick={() => void copyText("send")}>Send my copied text</button>
      </div>
      {showFiles && may("files.read") && <PcFiles client={client} pc={pc} canSend={may("files.write")} />}
      {note && <p className="dev-note" role="status">{note}</p>}
      <div className="pcs-buttons">
        {problem && <button type="button" onClick={() => { setProblem(""); void check(); }}>Try again</button>}
        <button type="button" onClick={() => void rename()}>Rename</button>
        <button type="button" className="dev-remove" disabled={busy} onClick={() => void remove()}>Remove</button>
      </div>
    </section>
  );
}

/** The other PC's shared folders: copy a file to this PC's Downloads, or send one into a folder it lets others write to. */
function PcFiles({ client, pc, canSend }: { client: IrisClient; pc: OtherPc; canSend: boolean }) {
  const [shares, setShares] = useState<OtherPcShare[] | null>(null);
  const [share, setShare] = useState<OtherPcShare | null>(null);
  const [path, setPath] = useState("");
  const [items, setItems] = useState<OtherPcItem[] | null>(null);
  const [cut, setCut] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const turn = useRef(0);

  async function open(next: OtherPcShare | null, where: string) {
    const mine = ++turn.current;
    setShare(next);
    setPath(where);
    setItems(null);
    try {
      const reply = await client.otherPcFiles(pc.id, next?.id, where);
      if (mine !== turn.current) return;  // another folder was opened meanwhile
      if (next) { setItems((reply.items ?? []).filter((item) => !item.hidden)); setCut(!!reply.truncated); }
      else setShares((reply.shares ?? []).filter((item) => item.available !== false));
    } catch (error) {
      if (mine !== turn.current) return;
      setNote(words(error));
      if (next) setItems([]); else setShares([]);
    }
  }

  useEffect(() => { void open(null, ""); return () => { turn.current = -1; }; }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const inside = (name: string) => (path ? `${path}/${name}` : name);

  async function copy(item: OtherPcItem) {
    if (!share || busy) return;
    setBusy(true);
    setNote(`Copying ${item.name}…`);
    try {
      const saved = await client.copyFromOtherPc(pc.id, share.id, inside(item.name));
      setNote(`${saved.name} is in this PC's Downloads folder.`);
    } catch (error) {
      setNote(words(error));
    }
    setBusy(false);
  }

  async function sendFile(file: File | undefined) {
    if (!share || !file || busy) return;
    setBusy(true);
    setNote(`Sending ${file.name}…`);
    try {
      const sent = await client.sendToOtherPc(pc.id, share.id, path, file);
      setNote(`${sent.name} is on ${pc.name}.`);
      void open(share, path);
    } catch (error) {
      setNote(words(error));
    }
    setBusy(false);
  }

  return (
    <div className="pcs-files">
      {share && (
        <div className="pcs-buttons">
          <button type="button" onClick={() => void (path ? open(share, path.split("/").slice(0, -1).join("/")) : open(null, ""))}>Back</button>
          {canSend && share.write && (
            <label className="button">Send a file here
              <input type="file" className="sr-only" disabled={busy} onChange={(event) => { void sendFile(event.target.files?.[0]); event.target.value = ""; }} />
            </label>
          )}
          <span className="dev-caption">{[share.name, ...path.split("/").filter(Boolean)].join(" / ")}</span>
        </div>
      )}
      {!share ? (shares === null ? <Loading /> : shares.length === 0 ? <p className="dev-caption">{pc.name} shares no folder yet. Share one there, in Files.</p> : (
        <ul>{shares.map((item) => (
          <li key={item.id}><span>{item.name}</span><button type="button" onClick={() => void open(item, "")}>Open</button></li>
        ))}</ul>
      )) : items === null ? <Loading /> : items.length === 0 ? <p className="dev-caption">This folder is empty.</p> : (
        <ul>{items.map((item) => (
          <li key={item.name}>
            <span>{item.name}{!item.dir && <span className="dev-caption">{sizeText(item.size)}</span>}</span>
            {item.dir ? <button type="button" onClick={() => void open(share, inside(item.name))}>Open</button>
              : <button type="button" disabled={busy} aria-label={`Copy ${item.name} to this PC`} onClick={() => void copy(item)}>Copy here</button>}
          </li>
        ))}</ul>
      )}
      {cut && share && <p className="dev-caption">This folder has more files than can be listed here.</p>}
      {note && <p className="dev-note" role="status">{note}</p>}
    </div>
  );
}

// What the other PC calls the keys it takes (jarvis_core/remote_screen.KEYS).
const KEYS: Record<string, string> = {
  Enter: "enter", Backspace: "backspace", Escape: "escape", Tab: "tab", Delete: "delete", ArrowUp: "up", ArrowDown: "down",
  ArrowLeft: "left", ArrowRight: "right", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown",
};

/** The input for one key press, or null when this window keeps it (Shift+Tab leaves the picture). The other PC takes no Shift with a
 *  named key or with Ctrl, and without it the key means something else (send instead of a new line, undo instead of redo): not sent. */
export function keyInput(event: { key: string; ctrlKey: boolean; altKey: boolean; metaKey: boolean; shiftKey: boolean; altGraph?: boolean }) {
  const text = event.key.length === 1;
  if (text && (event.altGraph || (!event.ctrlKey && !event.altKey && !event.metaKey))) return { action: "type", text: event.key };
  if (event.altKey || event.metaKey || (event.shiftKey && event.key !== "Backspace")) return null;
  if (event.ctrlKey) return /^[a-z0-9]$/i.test(event.key) ? { action: "key", key: `ctrl_${event.key.toLowerCase()}` } : null;
  return KEYS[event.key] ? { action: "key", key: KEYS[event.key] } : null;
}

function PcScreen({ client, pc, onDone }: { client: IrisClient; pc: OtherPc; onDone: (why: string) => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const box = useRef<HTMLElement>(null);
  const watch = useRef<PhoneWatch | null>(null);
  const pressed = useRef(false);
  const moved = useRef(0);
  const wheel = useRef(0);
  const [ready, setReady] = useState(false);
  const [note, setNote] = useState("");
  const [closed, setClosed] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setReady(false);
    setClosed("");
    setNote("");
    let mine = true;
    watch.current = client.watchOtherPc(pc.id, {
      onPicture: async (head: PcPicture, payload) => {
        let offset = 0;
        const parts = head.tiles.map((tile) => {
          const piece = new Blob([payload.slice(offset, offset + tile[4])], { type: "image/jpeg" });
          offset += tile[4];
          return createImageBitmap(piece);
        });
        const pieces = await Promise.all(parts);
        const target = canvas.current;
        if (!mine || !target || !pieces.length) return;
        const width = head.w || (head.full ? pieces[0].width : 0);
        const height = head.h || (head.full ? pieces[0].height : 0);
        if (width && (target.width !== width || target.height !== height)) { target.width = width; target.height = height; }
        const paper = target.getContext("2d");
        pieces.forEach((piece, index) => { paper?.drawImage(piece, head.tiles[index][0], head.tiles[index][1]); piece.close(); });
        setReady(true);
      },
      onRefused: (why) => setNote(why),
      onClose: (why) => { if (mine) setClosed(why || "The live screen ended."); },
    });
    return () => { mine = false; watch.current?.close(); watch.current = null; };
  }, [client, pc.id, attempt]);

  const send = (input: Record<string, unknown>) => watch.current?.send({ type: "input", ...input });

  function spot(event: { clientX: number; clientY: number; currentTarget: Element }) {
    const area = event.currentTarget.getBoundingClientRect();
    const part = (value: number, size: number) => Math.min(1, Math.max(0, size ? value / size : 0));
    return { x: part(event.clientX - area.left, area.width), y: part(event.clientY - area.top, area.height) };
  }

  useEffect(() => { // React's own wheel listener is passive: it couldn't keep this page from scrolling
    const target = canvas.current;
    if (!target) return;
    const roll = (event: WheelEvent) => {
      event.preventDefault();
      wheel.current += event.deltaMode === 1 ? event.deltaY / 3 : event.deltaY / 100;
      const steps = Math.trunc(wheel.current);
      if (!steps) return;
      wheel.current -= steps;
      const area = target.getBoundingClientRect();
      send({ action: "scroll", amount: -steps, x: (event.clientX - area.left) / area.width, y: (event.clientY - area.top) / area.height });
    };
    target.addEventListener("wheel", roll, { passive: false });
    return () => target.removeEventListener("wheel", roll);
  }, []);

  return (
    <section className="dev-panel pcs-screen" ref={box} aria-label={`Screen of ${pc.name}`}>
      <div className="dev-spread">
        <h2>{pc.name}</h2>
        <div className="pcs-buttons">
          <button type="button" onClick={() => {
            if (document.fullscreenElement) void document.exitFullscreen(); else void box.current?.requestFullscreen?.().catch(() => undefined);
          }}>Full screen</button>
          <button type="button" onClick={() => onDone("")}>Stop</button>
        </div>
      </div>
      {closed && (
        <div className="pcs-buttons">
          <p className="error" role="alert">{closed}</p>
          <button type="button" className="primary" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        </div>
      )}
      <div className={closed ? "pcs-view ended" : "pcs-view"}>
        {!ready && !closed && <p className="dev-caption" role="status">Waiting for the picture…</p>}
        <canvas ref={canvas} className="pcs-canvas" tabIndex={0} hidden={!ready} aria-label={`Live screen of ${pc.name}`}
          onContextMenu={(event) => event.preventDefault()}
          onPointerDown={(event) => {
            event.preventDefault();
            event.currentTarget.focus();
            if (event.button === 2) { send({ action: "right", ...spot(event) }); return; }
            if (event.button !== 0) return;
            pressed.current = true;
            event.currentTarget.setPointerCapture?.(event.pointerId);
            send({ action: "down", ...spot(event) });
          }}
          onPointerMove={(event) => {
            const now = performance.now();
            if (now - moved.current < 33) return;
            moved.current = now;
            send({ action: "move", ...spot(event) });
          }}
          onPointerUp={(event) => { if (event.button === 0 && pressed.current) { pressed.current = false; send({ action: "up", ...spot(event) }); } }}
          onPointerCancel={(event) => { if (pressed.current) { pressed.current = false; send({ action: "up", ...spot(event) }); } }}
          onKeyDown={(event) => {
            const input = keyInput({ key: event.key, ctrlKey: event.ctrlKey, altKey: event.altKey, metaKey: event.metaKey, shiftKey: event.shiftKey,
              altGraph: event.getModifierState("AltGraph") });
            if (!input) return;
            event.preventDefault();
            event.stopPropagation();
            send(input);
          }} />
      </div>
      {!closed && <p className="dev-caption">Click the picture to use its mouse and keyboard. Shift+Tab leaves the picture. Sound isn't sent.</p>}
      {note && <p className="dev-note" role="status">{note}</p>}
    </section>
  );
}
