import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  getArticle, getCategories, getFaq, getFlows, getTours, previewDiagnostics, runFlow, searchHelp, sendFeedback,
  type Detail, type FaqItem, type FlowAction, type FlowInfo, type FlowResult, type HelpArticle,
  type HelpCategory, type HelpClient, type HelpHit, type HelpLang, type Preview, type TourInfo,
} from "../helpApi";
import {
  readList, rememberRecent, savedDetail, savedLang, saveDetail, saveLang, TAMIL_UI_REVIEWED, toggleSaved, WORDS, type Remembered, type Words,
} from "../help";
import type { Section } from "../nav";
import { ActionButtons } from "../ui/HelpActions";
import SupportReportPanel from "../ui/HelpSupport";
import { pausedTour, startTour } from "../ui/Tour";
import "./Help.css";

type Tab = "browse" | "faq" | "troubleshoot" | "tours" | "support";
const SUGGESTIONS = ["My AI is not working", "My phone cannot connect", "Iris cannot hear me", "The download is stuck"];
const message = (error: unknown) => (error instanceof Error ? error.message : "Help could not be read.");

export function Feedback({ client, articleId, lang, words }: { client: HelpClient; articleId: string; lang: HelpLang; words: Words }) {
  const [state, setState] = useState<"ask" | "report" | "done" | "error">("ask");
  const [note, setNote] = useState("");
  const noteId = useId();
  async function send(kind: "helpful" | "not_helpful" | "incorrect", text = "") {
    try {
      await sendFeedback(client, kind, articleId, text, lang);
      setState("done");
    } catch {
      setState("error");
    }
  }
  if (state === "done") return <p role="status" className="muted small">{words.thanks}</p>;
  return (
    <div className="help-feedback">
      <span id={`${noteId}-q`}>{words.helpful}</span>
      <button type="button" className="small-button" aria-describedby={`${noteId}-q`} onClick={() => void send("helpful")}>{words.yes}</button>
      <button type="button" className="small-button" aria-describedby={`${noteId}-q`} onClick={() => void send("not_helpful")}>{words.no}</button>
      <button type="button" className="small-button link" aria-expanded={state === "report"} onClick={() => setState(state === "report" ? "ask" : "report")}>{words.report}</button>
      {state === "report" && (
        <form className="help-report" onSubmit={(event) => { event.preventDefault(); void send("incorrect", note); }}>
          <label htmlFor={noteId}>{words.note}</label>
          <textarea id={noteId} value={note} maxLength={500} rows={3} onChange={(event) => setNote(event.target.value)} />
          <button type="submit" className="small-button primary">{words.send}</button>
        </form>
      )}
      {state === "error" && <p role="alert" className="small">Could not save. Try again.</p>}
    </div>
  );
}

function ArticleView({ client, article, lang, detail, words, onNavigate, onOpen, saved, onSave }: {
  client: HelpClient; article: HelpArticle; lang: HelpLang; detail: Detail; words: Words;
  onNavigate: (section: Section, tab?: string) => void; onOpen: (id: string) => void; saved: boolean; onSave: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [article.id]);
  return (
    <article className="help-article" aria-labelledby="help-article-title">
      <h2 id="help-article-title" ref={heading} tabIndex={-1}>{article.title}</h2>
      <div className="badges">
        <span className="badge">{article.difficulty}</span>
        {article.experimental && <span className="badge warn">{words.experimental}</span>}
        <button type="button" className="small-button" aria-pressed={saved} onClick={onSave}>{saved ? words.unsaved : words.save}</button>
      </div>
      {article.notice === "tamil_not_reviewed" && <p className="help-note" role="note">{words.notReviewed}</p>}
      {article.notice === "tamil_unavailable_showing_english" && <p className="help-note" role="note">{words.noTamil}</p>}
      <p className="help-lead">{article.summary}</p>
      {article.steps.length > 0 && (
        <>
          <h3>{words.steps}</h3>
          <ol>{article.steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
        </>
      )}
      {detail === "advanced" && (
        <>
          {article.body && <p>{article.body}</p>}
          {article.troubleshooting.length > 0 && <ul>{article.troubleshooting.map((tip, index) => <li key={index}>{tip}</li>)}</ul>}
          <dl className="help-meta">
            <dt>Article</dt><dd className="mono">{article.id}</dd>
            {article.error_codes.length > 0 && <><dt>Error codes</dt><dd className="mono">{article.error_codes.join(", ")}</dd></>}
            <dt>Checked against</dt><dd className="mono">{article.last_verified_commit}</dd>
          </dl>
        </>
      )}
      <ActionButtons actions={article.nav_actions} onNavigate={onNavigate} />
      <Feedback key={article.id} client={client} articleId={article.id} lang={lang} words={words} />
      {article.related.length > 0 && (
        <>
          <h3>{words.related}</h3>
          <ul className="help-related">
            {article.related.map((hit) => <li key={hit.id}><button type="button" className="link" onClick={() => onOpen(hit.id)}>{hit.title}</button></li>)}
          </ul>
        </>
      )}
    </article>
  );
}

function Troubleshoot({ client, words, onNavigate, onOpen }: {
  client: HelpClient; words: Words; onNavigate: (section: Section, tab?: string) => void; onOpen: (id: string) => void;
}) {
  const [flows, setFlows] = useState<FlowInfo[]>([]);
  const [chosen, setChosen] = useState<FlowInfo | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [result, setResult] = useState<FlowResult | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { void getFlows(client).then(setFlows, (e) => setError(message(e))); }, [client]);

  function choose(flow: FlowInfo) { setChosen(flow); setPreview(null); setResult(null); setError(""); }
  async function readStatus() {
    setError("");
    try { setPreview(await previewDiagnostics(client)); } catch (e) { setError(message(e)); }
  }
  async function run() {
    if (!chosen || !preview) return;
    try { setResult(await runFlow(client, chosen.id, preview.snapshot)); setPreview(null); } catch (e) { setError(message(e)); }
  }
  const nextButtons = (result?.next_actions ?? []).filter((a: FlowAction) => a.type === "navigate" && a.action);
  return (
    <div className="help-trouble">
      <ul className="help-flows" aria-label={words.troubleshoot}>
        {flows.map((flow) => (
          <li key={flow.id}>
            <button type="button" className={chosen?.id === flow.id ? "help-flow active" : "help-flow"} aria-pressed={chosen?.id === flow.id} onClick={() => choose(flow)}>
              {flow.title}
            </button>
          </li>
        ))}
      </ul>
      <section className="card help-flow-panel" aria-live="polite">
        {!chosen && <p className="muted">{words.noFlowYet}</p>}
        {chosen && (
          <>
            <h3>{chosen.title}</h3>
            <div className="help-actions">
              <button type="button" className="small-button" onClick={() => onOpen(chosen.article_id)}>{words.openArticle}</button>
              {!preview && <button type="button" className="small-button primary" onClick={() => void readStatus()}>{words.runCheck}</button>}
            </div>
            <p className="muted small">{words.shareNothing}</p>
            {preview && (
              <div className="help-preview" role="group" aria-label="Preview">
                <p className="small">{preview.note}</p>
                <table><tbody>{preview.rows.map((row) => <tr key={row.field}><th scope="row">{row.field}</th><td className="mono">{row.value}</td></tr>)}</tbody></table>
                {preview.rows.length === 0 && <p className="muted small">{words.none}</p>}
                <div className="help-actions">
                  <button type="button" className="small-button primary" onClick={() => void run()}>{words.useValues}</button>
                  <button type="button" className="small-button" onClick={() => setPreview(null)}>{words.cancel}</button>
                </div>
              </div>
            )}
            {result && (
              <div className="help-result">
                <p className="badge">{result.outcome.replace(/_/g, " ")}</p>
                <ol>{result.steps.map((step) => (
                  <li key={step.id} className={`help-step ${step.status}`}>
                    <strong>{step.question}</strong> <span className="pill">{step.status}</span>
                    <div className="small">{step.explanation}</div>
                  </li>))}
                </ol>
                {result.next_actions.filter((a) => a.type === "instruction").map((a, i) => <p key={i} className="help-note">{a.text}</p>)}
                <ActionButtons actions={nextButtons.map((a) => ({ target: resolveTarget(a), label: labelFor(a) }))} onNavigate={onNavigate} />
              </div>
            )}
            {error && <p role="alert">{error}</p>}
          </>
        )}
      </section>
    </div>
  );
}

function Tours({ client, lang, words }: { client: HelpClient; lang: HelpLang; words: Words }) {
  const [tours, setTours] = useState<TourInfo[]>([]);
  const [error, setError] = useState("");
  const paused = pausedTour();
  useEffect(() => { void getTours(client, lang).then(setTours, (e) => setError(message(e))); }, [client, lang]);
  return (
    <div className="help-tours-wrap">
      <p className="muted">{words.tourIntro}</p>
      {error && <p role="alert" className="help-error">{error}</p>}
      <ul className="help-tours" aria-label={words.tours}>
        {tours.map((tour) => (
          <li key={tour.id}>
            <strong>{tour.title}</strong>
            <span className="muted">{tour.summary}</span>
            {tour.notice === "tamil_not_reviewed" && <span className="help-note small" role="note">{words.notReviewed}</span>}
            <div className="help-actions">
              <button type="button" className="small-button primary" onClick={() => startTour(tour.id)}>{words.tourStart}</button>
              {paused?.id === tour.id && <button type="button" className="small-button" onClick={() => startTour(tour.id, true)}>{words.tourResume}</button>}
            </div>
          </li>
        ))}
        {tours.length === 0 && !error && <li className="muted">{words.tourNone}</li>}
      </ul>
    </div>
  );
}

const SECTION_FOR_ACTION = (a: FlowAction): { screen?: string; tab?: string } => {
  const p = a.params ?? {};
  if (a.action === "desktop.open_section") return { screen: p.section === "models" ? "ai-hub" : p.section };
  if (a.action === "desktop.open_ai_hub") return { screen: "ai-hub", tab: p.tab };
  if (a.action === "desktop.open_settings") return { screen: "settings", tab: p.tab };
  if (a.action === "desktop.open_devices") return { screen: "devices", tab: p.tab };
  return {};
};
const resolveTarget = SECTION_FOR_ACTION;
const labelFor = (a: FlowAction) => ({
  "desktop.open_section": "Open " + (a.params?.section ?? "screen"), "desktop.open_ai_hub": "Open the AI Hub",
  "desktop.open_settings": "Open Settings", "desktop.open_devices": "Open My devices",
}[a.action ?? ""] ?? "Open");

export default function Help({ client, onNavigate, openArticle, onArticleOpened }: {
  client: HelpClient; onNavigate: (section: Section, tab?: string) => void; openArticle?: string | null; onArticleOpened?: () => void;
}) {
  const [lang, setLang] = useState<HelpLang>(savedLang);
  const [detail, setDetail] = useState<Detail>(savedDetail);
  const [tab, setTab] = useState<Tab>("browse");
  const [categories, setCategories] = useState<HelpCategory[]>([]);
  const [category, setCategory] = useState<string>("");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<HelpHit[]>([]);
  const [faq, setFaq] = useState<FaqItem[]>([]);
  const [article, setArticle] = useState<HelpArticle | null>(null);
  const [error, setError] = useState("");
  const [recent, setRecent] = useState<Remembered[]>(() => readList("help.recent"));
  const [saved, setSaved] = useState<Remembered[]>(() => readList("help.saved"));
  const latest = useRef(0);
  const words = WORDS[lang];

  useEffect(() => { void getCategories(client, lang).then((r) => setCategories(r.categories), (e) => setError(message(e))); }, [client, lang]);
  useEffect(() => {
    const ticket = ++latest.current;
    const timer = window.setTimeout(() => {
      searchHelp(client, query, lang, undefined, category || undefined).then((hits) => { if (ticket === latest.current) { setResults(hits); setError(""); } },
        (e) => { if (ticket === latest.current) setError(message(e)); });
    }, query ? 180 : 0);
    return () => window.clearTimeout(timer);
  }, [client, query, lang, category]);
  useEffect(() => { if (tab === "faq") void getFaq(client, lang).then(setFaq, (e) => setError(message(e))); }, [client, lang, tab]);

  const open = useCallback(async (id: string) => {
    try {
      const found = await getArticle(client, id, lang);
      setArticle(found);
      setTab("browse");
      rememberRecent({ id: found.id, title: found.title });
      setRecent(readList("help.recent"));
    } catch (e) { setError(message(e)); }
  }, [client, lang]);

  useEffect(() => { if (openArticle) { void open(openArticle); onArticleOpened?.(); } }, [openArticle, open, onArticleOpened]);

  function changeLang(next: HelpLang) { setLang(next); saveLang(next); }
  const shownId = useRef<string | null>(null);
  shownId.current = article?.id ?? null;
  useEffect(() => { if (shownId.current) void getArticle(client, shownId.current, lang).then(setArticle, (e) => setError(message(e))); }, [client, lang]);
  function changeDetail(next: Detail) { setDetail(next); saveDetail(next); }
  const isSaved = (id: string) => saved.some((item) => item.id === id);

  return (
    <section className="help" aria-labelledby="help-title">
      <header className="help-head">
        <h2 id="help-title">{words.title}</h2>
        <span className="badge help-offline">{words.offline}</span>
        <div className="help-switch" role="group" aria-label="Language">
          <button type="button" aria-pressed={lang === "en"} onClick={() => changeLang("en")}>English</button>
          <button type="button" aria-pressed={lang === "ta"} lang="ta" onClick={() => changeLang("ta")}>தமிழ்</button>
        </div>
        <div className="help-switch" role="group" aria-label="Detail">
          <button type="button" aria-pressed={detail === "simple"} onClick={() => changeDetail("simple")}>{words.simple}</button>
          <button type="button" aria-pressed={detail === "advanced"} onClick={() => changeDetail("advanced")}>{words.advanced}</button>
        </div>
      </header>
      <form className="help-search" role="search" onSubmit={(event) => event.preventDefault()}>
        <input type="search" aria-label={words.search} placeholder={words.search} value={query} maxLength={300}
               onChange={(event) => { setQuery(event.target.value); setArticle(null); setTab("browse"); }} />
        <div className="help-chips">
          {SUGGESTIONS.map((text) => <button key={text} type="button" className="small-button chip" onClick={() => { setQuery(text); setArticle(null); setTab("browse"); }}>{text}</button>)}
        </div>
      </form>
      <div className="help-tabs" role="tablist" aria-label="Help sections">
        {(["browse", "faq", "troubleshoot", "tours", "support"] as Tab[]).map((id) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? "active" : ""}
                  onClick={() => { setTab(id); if (id !== "browse") setArticle(null); }}>{{ browse: words.browse, faq: words.faq, troubleshoot: words.troubleshoot, tours: words.tours, support: words.support }[id]}</button>
        ))}
      </div>
      {lang === "ta" && !TAMIL_UI_REVIEWED && <p className="help-note" role="note" data-testid="tamil-ui-notice">{words.uiNotReviewed}</p>}
      {error && <p role="alert" className="help-error">{error}</p>}
      <div className="help-layout">
        <nav aria-label={words.categories} className="help-cats">
          <h3 className="eyebrow">{words.categories}</h3>
          <button type="button" aria-current={category === "" ? "true" : undefined} className={category === "" ? "active" : ""} onClick={() => { setCategory(""); setArticle(null); setTab("browse"); }}>{words.all}</button>
          {categories.map((item) => (
            <button key={item.id} type="button" aria-current={category === item.id ? "true" : undefined} className={category === item.id ? "active" : ""}
                    onClick={() => { setCategory(item.id); setArticle(null); setTab("browse"); }}>{item.label}</button>
          ))}
        </nav>
        <div className="help-main">
          {tab === "browse" && article && (
            <>
              <button type="button" className="small-button" onClick={() => setArticle(null)}>{words.back}</button>
              <ArticleView client={client} article={article} lang={lang} detail={detail} words={words} onNavigate={onNavigate} onOpen={(id) => void open(id)}
                           saved={isSaved(article.id)} onSave={() => setSaved(toggleSaved({ id: article.id, title: article.title }))} />
            </>
          )}
          {tab === "browse" && !article && (
            <ul className="help-list" aria-label={words.all}>
              {results.map((hit) => (
                <li key={hit.id}>
                  <button type="button" className="help-card" onClick={() => void open(hit.id)}>
                    <strong>{hit.title}</strong>
                    <span className="muted">{hit.summary}</span>
                    {hit.experimental && <span className="badge warn">{words.experimental}</span>}
                  </button>
                </li>
              ))}
              {results.length === 0 && <li className="muted">{words.noResults}</li>}
            </ul>
          )}
          {tab === "faq" && (
            <ul className="help-list" aria-label={words.faq}>
              {faq.filter((item) => !category || item.category === category).map((item) => (
                <li key={item.id}>
                  <details>
                    <summary>{item.question}</summary>
                    <p>{item.answer}</p>
                    {item.tamil_fallback && <p className="muted small">{words.noTamil}</p>}
                    <button type="button" className="link" onClick={() => void open(item.id)}>{words.openArticle}</button>
                  </details>
                </li>
              ))}
            </ul>
          )}
          {tab === "tours" && <Tours client={client} lang={lang} words={words} />}
          {tab === "support" && <SupportReportPanel client={client} words={words} />}
          {tab === "troubleshoot" && <Troubleshoot client={client} words={words} onNavigate={onNavigate} onOpen={(id) => void open(id)} />}
        </div>
        <aside className="help-side" aria-label="Your help">
          <section className="card"><h3>{words.recent}</h3>
            {recent.length === 0 ? <p className="muted small">{words.none}</p> : <ul>{recent.map((item) => <li key={item.id}><button type="button" className="link" onClick={() => void open(item.id)}>{item.title}</button></li>)}</ul>}
          </section>
          <section className="card"><h3>{words.saved}</h3>
            {saved.length === 0 ? <p className="muted small">{words.none}</p> : <ul>{saved.map((item) => <li key={item.id}><button type="button" className="link" onClick={() => void open(item.id)}>{item.title}</button></li>)}</ul>}
          </section>
        </aside>
      </div>
    </section>
  );
}
