import { useEffect, useRef, useState } from "react";

const TURN = 400;    // ms: a local answer comes in a few, too fast to see that the press did anything
const SAID = 1600;   // ms the result stays

/** "Refresh" that shows it was pressed. `onRefresh` answers true when the new data really arrived; only then does it say "Updated". */
export default function RefreshButton({ onRefresh, label = "Refresh", className = "", disabled = false }: {
  onRefresh: () => Promise<boolean>; label?: string; className?: string; disabled?: boolean;
}) {
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const alive = useRef(true);
  const timer = useRef(0);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; window.clearTimeout(timer.current); };
  }, []);

  async function press() {
    if (state === "busy") return;
    window.clearTimeout(timer.current);
    setState("busy");
    const [ok] = await Promise.all([onRefresh().catch(() => false), new Promise((next) => window.setTimeout(next, TURN))]);
    if (!alive.current) return;
    setState(ok ? "done" : "idle");
    if (ok) timer.current = window.setTimeout(() => setState("idle"), SAID);
  }

  return (
    <>
      <button type="button" className={`refresh ${className}`.trim()} data-state={state} aria-label={label}
              aria-disabled={state === "busy" || undefined} disabled={disabled} onClick={() => void press()}>
        <svg className="icon" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
          {state === "done" ? <path d="m5 12.5 4.5 4.5L19 7.5" /> : <path d="M20 11a8 8 0 1 0-2.3 6.3M20 5v6h-6" />}
        </svg>
        {/* Both words share one cell, so the button keeps its width. */}
        <span className="refresh-words" aria-hidden="true">
          <span data-on={state !== "done"}>{label}</span>
          <span data-on={state === "done"}>Updated</span>
        </span>
      </button>
      <span className="sr-only" role="status">{state === "done" ? "Updated" : ""}</span>
    </>
  );
}
