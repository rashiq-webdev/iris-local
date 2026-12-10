import { useEffect, useId, useRef, useState } from "react";
import { ask, sendFeedback, type AskResult, type HelpClient } from "../helpApi";
import { rephraseChoice, savedLang, saveRephrase, TAMIL_UI_REVIEWED, WORDS } from "../help";
import { ActionButtons } from "./HelpActions";
import QuickCheck from "./HelpQuickCheck";
import { SECTIONS, type Section } from "../nav";
import "../views/Help.css";

interface Turn { id: number; question: string; result?: AskResult; error?: string; rated?: boolean }

/** The floating Help AI panel: ordinary in-app DOM (no overlay permission, no extra window). Ctrl+/ toggles it. */
export default function HelpPanel({ client, section, onNavigate, onOpenArticle, onOpenCenter }: {
  client: HelpClient; section: Section; onNavigate: (section: Section, tab?: string) => void;
  onOpenArticle: (id: string) => void; onOpenCenter: () => void;
}) {
  const [state, setState] = useState<"closed" | "open" | "min">("closed");
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [rephrase, setRephrase] = useState(rephraseChoice);
  const input = useRef<HTMLInputElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const next = useRef(1);
  const titleId = useId();
  const lang = savedLang();
  const words = WORDS[lang];
  const found = SECTIONS.find((item) => item.id === section);
  const here = found?.title ?? found?.label ?? section;
  const last = [...turns].reverse().find((turn) => turn.result)?.result;

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key === "/") {
        event.preventDefault();
        setState((now) => {
          if (now === "open") return "closed";
          if (now === "closed") opener.current = document.activeElement as HTMLElement | null;
          return "open";
        });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => { if (state === "open") input.current?.focus(); }, [state]);

  function close() {
    setState("closed");
    opener.current?.focus?.();
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const question = text.trim();
    if (!question || busy) return;
    const id = next.current++;
    setText("");
    setBusy(true);
    setTurns((all) => [...all, { id, question }].slice(-8));
    try {
      const result = await ask(client, question, lang, section, rephrase);
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, result } : turn)));
    } catch (error) {
      setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, error: error instanceof Error ? error.message : "Help could not be read." } : turn)));
    } finally {
      setBusy(false);
    }
  }

  async function rate(turn: Turn, kind: "helpful" | "not_helpful") {
    setTurns((all) => all.map((item) => (item.id === turn.id ? { ...item, rated: true } : item)));
    try { await sendFeedback(client, kind, turn.result?.sources[0]?.id ?? null, "", lang); } catch { /* the rating stays local only when the server is down */ }
  }

  if (state === "closed") return null;
  if (state === "min") {
    return (
      <button type="button" className="help-orb" aria-label={`${words.panelTitle} (Ctrl+/)`} onClick={() => setState("open")}>Iris</button>
    );
  }
  const mode = last?.mode;
  return (
    <div className="help-panel" role="dialog" aria-modal="false" aria-labelledby={titleId}
         onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); close(); } }}>
      <header>
        <strong id={titleId}>{words.panelTitle}</strong>
        <span className="chip-context" data-testid="help-context">{words.onScreen}: {here}</span>
        <kbd>Ctrl+/</kbd>
        <button type="button" className="icon-button" aria-label={words.minimize} onClick={() => setState("min")}>–</button>
        <button type="button" className="icon-button" aria-label={words.close} onClick={close}>×</button>
      </header>
      {lang === "ta" && !TAMIL_UI_REVIEWED && <p className="help-note small" role="note">{words.uiNotReviewed}</p>}
      <div className="help-log" role="log" aria-live="polite" aria-label="Conversation">
        {turns.length === 0 && <p className="muted small">{words.askPlaceholder}</p>}
        {turns.map((turn) => (
          <div key={turn.id} className="help-turn">
            <p className="help-q">{turn.question}</p>
            {turn.error && <p role="alert">{turn.error}</p>}
            {turn.result && (
              <div className="help-a">
                {turn.result.answer && <p className="help-model">{turn.result.answer}</p>}
                {!turn.result.matched && <p>{words.noMatch}</p>}
                {turn.result.articles.slice(0, turn.result.answer ? 1 : 2).map((item, index) => (
                  <div key={item.id}>
                    <h4>{item.title}</h4>
                    {!turn.result?.answer && <p>{item.summary}</p>}
                    {!turn.result?.answer && index === 0 && item.steps.length > 0 && <ol>{item.steps.slice(0, 5).map((step, i) => <li key={i}>{step}</li>)}</ol>}
                    <button type="button" className="link" onClick={() => { onOpenArticle(item.id); setState("min"); }}>{words.openArticle}</button>
                  </div>
                ))}
                {turn.result.sources.length > 0 && (
                  <p className="small muted">{words.sources}: {turn.result.sources.map((s) => s.title).join("; ")}</p>
                )}
                <ActionButtons actions={turn.result.actions} onNavigate={(target, tab) => { if (tab) onNavigate(target, tab); else onNavigate(target); setState("min"); }} />
                <div className="help-feedback">
                  {turn.rated ? <span className="muted small">{words.thanks}</span> : (
                    <>
                      <span>{words.helpful}</span>
                      <button type="button" className="small-button" onClick={() => void rate(turn, "helpful")}>{words.yes}</button>
                      <button type="button" className="small-button" onClick={() => void rate(turn, "not_helpful")}>{words.no}</button>
                    </>
                  )}
                </div>
              </div>
            )}
          </div>
        ))}
      </div>
      <QuickCheck client={client} words={words} onNavigate={(target, tab) => { onNavigate(target, tab); setState("min"); }}
                  onOpenArticle={(id) => { onOpenArticle(id); setState("min"); }} />
      <form onSubmit={(event) => void submit(event)}>
        <input ref={input} value={text} maxLength={400} aria-label={words.askPlaceholder} placeholder={words.askPlaceholder}
               onChange={(event) => setText(event.target.value)} />
        <button type="submit" className="primary" disabled={busy || !text.trim()}>{words.send}</button>
      </form>
      <footer>
        <label className="small">
          <input type="checkbox" checked={rephrase} onChange={(event) => { setRephrase(event.target.checked); saveRephrase(event.target.checked); }} /> {words.rephrase}
        </label>
        <span className="badge" data-testid="help-mode" role="status">{mode === "model" ? words.modelBadge : words.offlineBadge}</span>
        <button type="button" className="link small" onClick={() => { onOpenCenter(); setState("min"); }}>{words.openCenter}</button>
      </footer>
    </div>
  );
}
