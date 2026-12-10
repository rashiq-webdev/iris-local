import { useEffect, useRef, useState } from "react";
import type { JarvisClient, PhoneWatch } from "../api";
import type { MirrorStream } from "../types";
import { BRAND } from "../branding";

/** The phone's screen on the PC (Jarvis Connect C8). The phone starts it (Android asks every time); this view
 *  watches and, if both the phone's switch and "Let the PC control this phone" allow it, taps and swipes. */
export default function PhoneScreen({ client }: { client: JarvisClient }) {
  const [streams, setStreams] = useState<MirrorStream[]>([]);
  const [watching, setWatching] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const canvas = useRef<HTMLCanvasElement>(null);
  const watch = useRef<PhoneWatch | null>(null);
  const press = useRef<{ x: number; y: number; t: number } | null>(null);

  useEffect(() => {
    const load = () => client.mirrorStatus().then((s) => setStreams(s.streams)).catch(() => undefined);
    void load();
    const timer = window.setInterval(load, 3000);
    return () => { window.clearInterval(timer); watch.current?.close(); };
  }, []);

  function start(device: string) {
    watch.current?.close();
    if (!("VideoDecoder" in window)) { setNote("This window can't decode video."); return; }
    let decoder: VideoDecoder | null = null;
    let shape = "";
    let stamp = 0;
    let waitKey = true;
    setWatching(device);
    setNote("Waiting for the phone's picture…");
    watch.current = client.watchPhone(device, {
      onFrame: async (head, payload) => {
        const target = canvas.current;
        if (!target) return;
        if (head.key) {
          const next = `${head.codec} ${head.w}x${head.h}`;
          if (!decoder || decoder.state === "closed" || next !== shape) {
            decoder?.close();
            const ctx = target.getContext("2d");
            decoder = new VideoDecoder({
              output: (frame) => {
                if (target.width !== frame.displayWidth || target.height !== frame.displayHeight) {
                  target.width = frame.displayWidth; target.height = frame.displayHeight;
                }
                ctx?.drawImage(frame, 0, 0); frame.close();
              },
              error: () => { waitKey = true; shape = ""; watch.current?.send({ type: "key" }); },
            });
            decoder.configure({ codec: String(head.codec), codedWidth: Number(head.w), codedHeight: Number(head.h), optimizeForLatency: true });
            shape = next;
          }
          waitKey = false;
          setNote("");
        }
        if (!waitKey && decoder && decoder.state === "configured") {
          decoder.decode(new EncodedVideoChunk({ type: head.key ? "key" : "delta", timestamp: (stamp += 33333), data: payload }));
        }
      },
      onRefused: (why) => setNote(why),
      onClose: (reason) => { decoder?.close(); setWatching(null); setNote(reason || "Stopped."); },
    });
  }

  function spot(event: React.PointerEvent<HTMLCanvasElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    return { x: (event.clientX - box.left) / box.width, y: (event.clientY - box.top) / box.height };
  }

  return (
    <div className="page dev-sub">
      <header className="topbar">
        <div>
          <h1>Phone screen</h1>
          <p className="muted">
            Start "Mirror to PC" in the {BRAND.assistant} app on the phone (Android asks each time). To tap and swipe from here, turn on
            "Let the PC control this phone" in My devices and the control switch on the phone. Secure screens (banking,
            passwords) show black.
          </p>
        </div>
        {watching && <button onClick={() => { watch.current?.close(); setWatching(null); }}>Stop watching</button>}
      </header>
      {note && <p className="muted small">{note}</p>}
      {!watching && (streams.length === 0 ? <p className="muted">No phone is mirroring right now.</p> : (
        <ul className="plain-list">
          {streams.map((s) => (
            <li key={s.device} className="note-row">
              <div>
                <p>{s.name}</p>
                <span className="muted small">{s.width}×{s.height} · {s.control ? "control allowed on the phone" : "view only"}</span>
              </div>
              <button onClick={() => start(s.device)}>Watch</button>
            </li>
          ))}
        </ul>
      ))}
      {watching && (
        <section className="card phone-mirror">
          <canvas ref={canvas} className="phone-canvas"
            onPointerDown={(e) => { press.current = { ...spot(e), t: performance.now() }; }}
            onPointerUp={(e) => {
              const start = press.current; press.current = null;
              if (!start) return;
              const end = spot(e);
              const moved = Math.hypot(end.x - start.x, end.y - start.y);
              if (moved < 0.02) watch.current?.send({ type: "tap", x: end.x, y: end.y });
              else watch.current?.send({ type: "swipe", x1: start.x, y1: start.y, x2: end.x, y2: end.y, ms: Math.round(performance.now() - start.t) });
            }} />
          <div className="row">
            <button onClick={() => watch.current?.send({ type: "back" })}>Back</button>
            <button onClick={() => watch.current?.send({ type: "home" })}>Home</button>
            <button onClick={() => watch.current?.send({ type: "recents" })}>Recents</button>
          </div>
        </section>
      )}
    </div>
  );
}
