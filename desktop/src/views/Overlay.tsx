// The guide overlay page (shown in the transparent, click-through "overlay" window; src-tauri/src/overlay.rs).
// It only draws what /api/v1/guide/events says; it takes no input and sends nothing back.
import { invoke } from "@tauri-apps/api/core";
import { useEffect, useRef, useState } from "react";
import { JarvisClient } from "../api";
import { applyEvents, arrowHead, companionState, type CompanionState, type GuideFeed, type Origin, type Shape } from "../guideOverlay";
import "./Overlay.css";

const POLL_MS = 400;

export default function Overlay({ client: providedClient }: { client?: JarvisClient }) {
  const [client] = useState(() => providedClient ?? new JarvisClient());
  const [shapes, setShapes] = useState<Shape[]>([]);
  const [dot, setDot] = useState<CompanionState>("idle");
  const origin = useRef<Origin>({ x: 0, y: 0, scale: window.devicePixelRatio || 1 });

  useEffect(() => {
    document.documentElement.classList.add("overlay-root");
    let active = true;
    let cursor = 0;
    let timer: number | undefined;
    async function tick() {
      try {
        if (!client.signedIn) await client.signIn();
        const info = await invoke<Origin>("overlay_info").catch(() => null);
        if (info) origin.current = info;
        const feed = await client.request<GuideFeed>(`/api/v1/guide/events?since=${cursor}`, { cache: "no-store" });
        if (!active) return;
        if (feed.cursor < cursor) setShapes([]);  // the server restarted
        cursor = feed.cursor ?? cursor;
        setDot(companionState(feed.state));
        setShapes((current) => applyEvents(current, feed.events ?? [], origin.current, Date.now() / 1000));
      } catch {
        // The server is not reachable yet; the next poll tries again.
      }
      if (active) timer = window.setTimeout(tick, POLL_MS);
    }
    void tick();
    return () => {
      active = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [client]);

  useEffect(() => {  // expired shapes fade off even when no new events arrive
    const id = window.setInterval(() => setShapes((current) => applyEvents(current, [], origin.current, Date.now() / 1000)), 1000);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div className="overlay" aria-hidden="true">
      <svg className="overlay-svg" width="100%" height="100%">
        {shapes.map((shape) => (
          <ShapeView key={shape.id} shape={shape} />
        ))}
      </svg>
      <div className={`overlay-dot overlay-dot-${dot}`} data-state={dot} />
    </div>
  );
}

function ShapeView({ shape }: { shape: Shape }) {
  const label = shape.label ? (
    <text className="overlay-label" x={shape.x + (shape.r ?? 0) + 12} y={shape.y - (shape.r ?? 0) - 8}>{shape.label}</text>
  ) : null;
  if (shape.kind === "arrow") {
    const [ax, ay, bx, by] = arrowHead(shape.x, shape.y, shape.x2!, shape.y2!);
    return (
      <g className="overlay-shape">
        <line className="overlay-stroke" x1={shape.x} y1={shape.y} x2={shape.x2} y2={shape.y2} />
        <polyline className="overlay-stroke" fill="none" points={`${ax},${ay} ${shape.x2},${shape.y2} ${bx},${by}`} />
        {shape.label ? <text className="overlay-label" x={shape.x} y={shape.y - 10}>{shape.label}</text> : null}
      </g>
    );
  }
  if (shape.kind === "highlight") {
    return (
      <g className="overlay-shape">
        <rect className="overlay-fill" x={shape.x} y={shape.y} width={shape.w} height={shape.h} rx="6" />
        {shape.label ? <text className="overlay-label" x={shape.x} y={shape.y - 8}>{shape.label}</text> : null}
      </g>
    );
  }
  return (
    <g className="overlay-shape">
      <circle className="overlay-stroke" cx={shape.x} cy={shape.y} r={shape.kind === "circle" ? shape.r : 22} />
      {shape.kind === "point" ? <circle className="overlay-core" cx={shape.x} cy={shape.y} r="5" /> : null}
      {shape.kind === "point" && shape.label ? <text className="overlay-label" x={shape.x + 32} y={shape.y - 6}>{shape.label}</text> : label}
    </g>
  );
}
