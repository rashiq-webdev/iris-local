// The confirmation pill page (shown in the small "pill" window; src-tauri/src/pill.rs, jarvis_core/confirm_pill.py).
// It reads the pending pill from /api/v1/guide/pill and sends Now / Cancel to /api/v1/guide/pill/result. Enter = Now and
// Esc = Cancel while the pill window has focus. Running out of time is decided by the server, not by this page.
import { invoke } from "@tauri-apps/api/core";
import { useCallback, useEffect, useRef, useState } from "react";
import { JarvisClient } from "../api";
import { ARM_MS, pendingPills, secondsLeft, shownSeconds, type Pill, type PillFeed, type PillTap } from "../confirmPill";
import "./ConfirmPill.css";

const POLL_MS = 350;

function prefersReducedMotion(): boolean {
  try {
    return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/** One pill card: the sentence, the countdown, Cancel and Now. No network; the caller decides what a tap does. */
export function PillCard({ pill, left, onTap, armMs = ARM_MS, reducedMotion = prefersReducedMotion() }: {
  pill: Pill;
  left: number;
  onTap: (tap: PillTap) => void;
  armMs?: number;
  reducedMotion?: boolean;
}) {
  const focusedAt = useRef<number | null>(null);
  const firstLeft = useRef(left);  // the bar's animation starts once, from the time left when this card first showed
  const seconds = shownSeconds(left);
  const consequence = pill.proceeds ? "Iris goes ahead when this reaches zero." : "Iris stops if you do nothing.";
  return (
    <div
      className="pill"
      role="group"
      aria-label="Iris asks before acting"
      tabIndex={0}
      data-reduced-motion={reducedMotion ? "true" : "false"}
      data-proceeds={pill.proceeds ? "true" : "false"}
      onFocus={() => { focusedAt.current = Date.now(); }}
      onBlur={() => { focusedAt.current = null; }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onTap("cancel");
        } else if (event.key === "Enter" && event.target === event.currentTarget) {
          event.preventDefault();
          if (focusedAt.current !== null && Date.now() - focusedAt.current >= armMs) onTap("now");
        }
      }}
    >
      <div className="pill-text">
        <p className="pill-summary" aria-live="assertive">{pill.summary}</p>
        <p className="pill-hint">{consequence} Enter = Now, Esc = Cancel.</p>
      </div>
      <span className="pill-count" role="timer" aria-label={`${seconds} seconds left`}>{seconds}</span>
      <div className="pill-buttons">
        <button type="button" className="pill-cancel" onClick={() => onTap("cancel")}>Cancel</button>
        <button type="button" className="pill-now" onClick={() => onTap("now")}>Now</button>
      </div>
      <div className="pill-bar" aria-hidden="true">
        <span style={reducedMotion ? { width: `${Math.round((left / pill.seconds) * 100)}%` } : { animationDuration: `${pill.seconds}s`, animationDelay: `-${Math.max(0, pill.seconds - firstLeft.current)}s` }} />
      </div>
    </div>
  );
}

export default function ConfirmPill({ client: providedClient }: { client?: JarvisClient }) {
  const [client] = useState(() => providedClient ?? new JarvisClient());
  const [pill, setPill] = useState<Pill | null>(null);
  const [left, setLeft] = useState(0);
  const seen = useRef<{ id: string; at: number } | null>(null);
  const answered = useRef<string | null>(null);

  useEffect(() => {
    document.documentElement.classList.add("pill-root");
    let active = true;
    let timer: number | undefined;
    async function tick() {
      try {
        if (!client.signedIn) await client.signIn();
        const feed = await client.request<PillFeed>("/api/v1/guide/pill?since=0", { cache: "no-store" });
        if (!active) return;
        const next = pendingPills(feed).find((candidate) => candidate.id !== answered.current) ?? null;
        if (next && seen.current?.id !== next.id) seen.current = { id: next.id, at: Date.now() };
        if (!next) seen.current = null;
        setPill(next);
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

  useEffect(() => {  // clicks reach the window only while a pill is on screen
    void invoke("pill_interactive", { on: pill !== null }).catch(() => undefined);
  }, [pill]);

  useEffect(() => {
    if (!pill) return;
    const update = () => setLeft(secondsLeft(pill, seen.current?.at ?? Date.now(), Date.now()));
    update();
    const id = window.setInterval(update, 200);
    return () => window.clearInterval(id);
  }, [pill]);

  const tap = useCallback(async (result: PillTap) => {
    if (!pill) return;
    answered.current = pill.id;
    setPill(null);  // hide at once; the server's answer is final either way
    try {
      await client.request("/api/v1/guide/pill/result", { method: "POST", body: JSON.stringify({ id: pill.id, result }) });
    } catch {
      // Already ended (timeout or stop): nothing to do.
    }
  }, [client, pill]);

  if (!pill) return <div className="pill-idle" aria-hidden="true" />;
  return <PillCard key={pill.id} pill={pill} left={left || pill.left} onTap={(result) => void tap(result)} />;
}
