import { useCallback, useEffect, useId, useRef, useState } from "react";
import { getTour, type HelpClient, type HelpTour } from "../helpApi";
import { fill, savedLang, WORDS } from "../help";
import { SECTIONS, type Section } from "../nav";
import { findAnchor } from "../tourAnchors";
import "../views/Help.css";

const EVENT = "iris:tour";
const KEY = "help.tour";
interface Progress { id: string; step: number }

function readProgress(): Progress | null {
  try {
    const value = JSON.parse(window.localStorage.getItem(KEY) ?? "null");
    return value && typeof value.id === "string" && Number.isInteger(value.step) && value.step >= 0 ? { id: value.id, step: value.step } : null;
  } catch { return null; }
}
function writeProgress(value: Progress | null) {
  try {
    if (value) window.localStorage.setItem(KEY, JSON.stringify(value));
    else window.localStorage.removeItem(KEY);
  } catch { /* the tour still works; it just cannot be resumed after a restart */ }
}

/** The paused tour, if any (for the Resume button in Help). */
export function pausedTour(): Progress | null { return readProgress(); }
/** Start a tour (or resume the paused one at its step) from anywhere. */
export function startTour(id: string, resume = false) {
  window.dispatchEvent(new CustomEvent(EVENT, { detail: { id, resume } }));
}

interface Box { top: number; left: number; width: number; height: number }

/** The in-app coach-mark overlay: ordinary DOM inside the app window (no OS overlay). Targets come only from the fixed
 * anchor registry (tourAnchors.ts). Esc pauses (resume later), "Skip tour" ends it. */
export function TourHost({ client, onNavigate }: { client: HelpClient; onNavigate: (section: Section, tab?: string) => void }) {
  const [tour, setTour] = useState<HelpTour | null>(null);
  const [step, setStep] = useState(0);
  const [box, setBox] = useState<Box | null>(null);
  const [searched, setSearched] = useState(false);
  const card = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const bodyId = useId();
  const words = WORDS[savedLang()];

  useEffect(() => {
    async function onStart(event: Event) {
      const detail = (event as CustomEvent<{ id: string; resume: boolean }>).detail;
      if (!detail || typeof detail.id !== "string") return;
      try {
        const found = await getTour(client, detail.id, savedLang());
        const saved = readProgress();
        const first = detail.resume && saved?.id === found.id ? Math.min(saved.step, found.steps.length - 1) : 0;
        opener.current = document.activeElement as HTMLElement | null;
        setTour(found);
        setStep(first);
      } catch { /* Help stays usable; the tour just does not start */ }
    }
    window.addEventListener(EVENT, onStart);
    return () => window.removeEventListener(EVENT, onStart);
  }, [client]);

  const current = tour?.steps[step];
  // Show the step's screen (and tab), remember where the user is, then look for the anchor for a moment (the view may still be loading).
  useEffect(() => {
    if (!tour || !current) return;
    writeProgress({ id: tour.id, step });
    const known = SECTIONS.find((item) => item.id === current.screen)?.id;
    if (known) onNavigate(known, current.tab ?? undefined);
    setBox(null);
    setSearched(false);
    let tries = 0;
    let scrolled = false;
    const measure = () => {
      const element = findAnchor(current.anchor);
      if (!element) return false;
      if (!scrolled) { scrolled = true; element.scrollIntoView?.({ block: "nearest" }); }
      const rect = element.getBoundingClientRect();
      // keep the old box object when nothing moved (the view may still be loading and shift the element)
      setBox((old) => (old && old.top === rect.top && old.left === rect.left && old.width === rect.width && old.height === rect.height
        ? old : { top: rect.top, left: rect.left, width: rect.width, height: rect.height }));
      setSearched(true);
      return true;
    };
    // Look for the anchor for 1.5 s (the view may be loading), then keep following it while the step is shown.
    const timer = window.setInterval(() => {
      tries += 1;
      if (!current.anchor) { window.clearInterval(timer); setSearched(true); return; }
      if (!measure() && tries >= 15) setSearched(true);
    }, 100);
    const follow = () => { if (findAnchor(current.anchor)) measure(); };
    window.addEventListener("resize", follow);
    window.addEventListener("scroll", follow, true);
    return () => { window.clearInterval(timer); window.removeEventListener("resize", follow); window.removeEventListener("scroll", follow, true); };
  }, [tour, step]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (tour) card.current?.focus(); }, [tour, step, searched]);

  const close = useCallback((forget: boolean) => {
    if (forget) writeProgress(null);
    setTour(null);
    setBox(null);
    opener.current?.focus?.();
  }, []);

  if (!tour || !current) return null;
  const last = step === tour.steps.length - 1;
  const width = Math.min(340, window.innerWidth - 24);
  const place = box
    ? { top: Math.min(Math.max(12, box.top + box.height + 12 > window.innerHeight - 190 ? box.top - 190 : box.top + box.height + 12), window.innerHeight - 200),
        left: Math.min(Math.max(12, box.left), Math.max(12, window.innerWidth - width - 12)) }
    : { top: Math.max(12, window.innerHeight - 230), left: Math.max(12, (window.innerWidth - width) / 2) };
  return (
    <>
      {box && <div className="tour-ring" aria-hidden="true" data-testid="tour-ring"
                   style={{ top: box.top - 4, left: box.left - 4, width: box.width + 8, height: box.height + 8 }} />}
      <div ref={card} className="tour-card" role="dialog" aria-modal="false" aria-labelledby={titleId} aria-describedby={bodyId}
           aria-label={words.tourLabel} tabIndex={-1} style={{ top: place.top, left: place.left, width }}
           onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); close(false); } }}>
        <p className="tour-count" role="status">{fill(words.tourStep, { n: step + 1, total: tour.steps.length })}</p>
        <h3 id={titleId}>{current.title}</h3>
        <p id={bodyId}>{current.body}</p>
        {current.anchor && searched && !box && <p className="muted small" role="note">{words.tourMissing}</p>}
        {tour.notice === "tamil_not_reviewed" && <p className="help-note small" role="note">{words.notReviewed}</p>}
        <div className="tour-actions">
          <button type="button" className="small-button" disabled={step === 0} onClick={() => setStep(step - 1)}>{words.tourBack}</button>
          {last
            ? <button type="button" className="small-button primary" onClick={() => close(true)}>{words.tourDone}</button>
            : <button type="button" className="small-button primary" onClick={() => setStep(step + 1)}>{words.tourNext}</button>}
          <button type="button" className="small-button" onClick={() => close(false)}>{words.tourPause}</button>
          <button type="button" className="small-button" onClick={() => close(true)}>{words.tourSkip}</button>
        </div>
      </div>
    </>
  );
}
