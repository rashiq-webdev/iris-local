import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../../api";
import { getHub } from "../../aiHub";
import type { HubView } from "../../aiHub";
import type { Section } from "../../nav";
import { LEVELS, STEP_IDS, type Intent, type SetupLevel, type SetupStatus, type StepId } from "../../onboardingApi";
import { Chip } from "../AiHub";
import { PairPanel, PhoneAccessPanel } from "../Devices";
import { MODE_TEXT } from "../Settings";
import { resolve, thisPc } from "../ModelStep";
import { BRAND } from "../../branding";
import SlowHint from "../../ui/SlowHint";

const message = (e: unknown) => e instanceof Error ? e.message : String(e);

export const STEP_TITLES: Record<StepId, string> = {
  welcome: "Welcome", intent: "What you need", check: "Your computer", model: "Choose your AI", prepare: "Prepare your AI",
  voice: "Voice", phone: "Your phone", privacy: "Privacy", chat: "First conversation", ready: "Ready",
};

const LEVEL_TEXT: Record<SetupLevel, [string, string]> = {
  easy: ["Easy", "Fewest choices. I pick the recommended settings."],
  standard: ["Standard", "A few choices, explained in plain words."],
  advanced: ["Advanced", "Every option, with the technical details."],
};

/** Step 1. The setup level is how much detail setup shows; it is separate from the permission mode (Safe, Assistant,
 *  Advanced) in Settings and never changes a permission. */
export function WelcomeStep({ level, onLevel, onStart }: { level: SetupLevel; onLevel: (level: SetupLevel) => void; onStart: () => void }) {
  return <section className="sw-body" aria-labelledby="sw-welcome-title">
    <h2 id="sw-welcome-title">Welcome to {BRAND.assistant}</h2>
    <ul className="sw-list">
      <li>Talk to your PC and get things done, by typing or by voice.</li>
      <li>Everything runs on this PC. Your words stay private.</li>
      <li>Nothing is downloaded until you say yes, and you can stop any time.</li>
    </ul>
    <div role="radiogroup" aria-label={`How much detail do you want in ${BRAND.setup}?`} className="sw-levels">
      {LEVELS.map(item => <label key={item} className="hub-card sw-level" data-checked={level === item}>
        <input type="radio" name="sw-level" value={item} checked={level === item} onChange={() => onLevel(item)} />
        <span><strong>{LEVEL_TEXT[item][0]}</strong><small>{LEVEL_TEXT[item][1]}</small></span>
      </label>)}
    </div>
    <p className="muted small">This only sets how much {BRAND.setup} shows. It does not change what {BRAND.assistant} is allowed to do.</p>
    <div className="sw-actions"><button className="primary" onClick={onStart}>Start</button></div>
  </section>;
}

const INTENT_CARDS: { id: Intent; title: string; note: string }[] = [
  { id: "chat", title: "Chat and questions", note: "Needs an AI on this PC." },
  { id: "pc", title: "Control my PC", note: "Open apps, set reminders, manage files. Always asks before anything risky." },
  { id: "voice", title: "Talk by voice", note: "Needs a microphone; voice add-ons are optional downloads." },
  { id: "phone", title: "Connect my phone", note: "Pair a phone with a code." },
  { id: "code", title: "Code and files", note: "Works best with a coding-friendly AI." },
];

/** Step 2. Choosing only preselects and skips later steps; it never installs anything. */
export function IntentStep({ intents, onSave, onSkip }: { intents: Intent[]; onSave: (intents: Intent[]) => void; onSkip: () => void }) {
  const [picked, setPicked] = useState<Intent[]>(intents);
  const toggle = (id: Intent) => setPicked(old => old.includes(id) ? old.filter(item => item !== id) : [...old, id]);
  return <section className="sw-body" aria-labelledby="sw-intent-title">
    <h2 id="sw-intent-title">What would you like help with?</h2>
    <p className="muted">Pick any. This only decides which steps come next; nothing is installed because of it.</p>
    <div className="sw-cards">
      {INTENT_CARDS.map(card => <label key={card.id} className="hub-card sw-level" data-checked={picked.includes(card.id)}>
        <input type="checkbox" checked={picked.includes(card.id)} onChange={() => toggle(card.id)} />
        <span><strong>{card.title}</strong><small>{card.note}</small></span>
      </label>)}
    </div>
    <div className="sw-actions">
      <button className="primary" onClick={() => onSave(picked)}>Continue</button>
      <button onClick={onSkip}>Skip</button>
    </div>
  </section>;
}

export type Verdict = "good" | "limited" | "none";
/** A plain-words answer to "can this PC run an AI", from the same fit classes the AI Hub computes. */
export function verdict(view: HubView): Verdict {
  if (view.reflex_only) return "none";
  const smart = resolve(view, view.recommendations.balanced)[0];
  if (smart && (smart.fit.class === "recommended" || smart.fit.class === "compatible")) return "good";
  return smart || resolve(view, view.recommendations.lite)[0] ? "limited" : "none";
}
const VERDICT_TEXT: Record<Verdict, string> = {
  good: "Good news: this PC can run a smart AI comfortably.",
  limited: "This PC can run a smaller, faster AI well. Bigger ones would be slow.",
  none: `This PC is short on memory for a local AI. ${BRAND.assistant} can still use quick commands (Reflex mode), and you can add an AI later.`,
};

/** Step 3. Real values only; a failed read says so and never blocks. */
export function CheckStep({ client, level, onDone }: { client: JarvisClient; level: SetupLevel; onDone: () => void }) {
  const [view, setView] = useState<HubView | null>(null);
  const [error, setError] = useState("");
  const alive = useRef(true);
  async function load() {
    setError("");
    try {
      const next = await getHub(client);
      if (alive.current) setView(next);
    } catch (reason) {
      if (alive.current) setError(message(reason));
    }
  }
  useEffect(() => { alive.current = true; void load(); return () => { alive.current = false; }; }, [client]);
  return <section className="sw-body" aria-labelledby="sw-check-title">
    <h2 id="sw-check-title">Checking your computer</h2>
    {!view && !error && <p role="status">Looking at this PC…</p>}
    {error && <div className="hub-card" role="status">
      <p>Could not check this PC. That is fine: you can continue and choose an AI yourself.</p>
      {level === "advanced" && <p className="muted small">{error}</p>}
      <button className="small-button" onClick={() => void load()}>Try again</button>
    </div>}
    {view && <>
      <p role="status"><strong>{VERDICT_TEXT[verdict(view)]}</strong></p>
      {level !== "easy" && <p className="ms-pc"><strong>This PC:</strong> {thisPc(view)}</p>}
    </>}
    <div className="sw-actions"><button className="primary" onClick={onDone}>Continue</button></div>
  </section>;
}

/** Step 7. Pairing is the Devices panel itself: a one-time code, valid for a few minutes. */
export function PhoneStep({ client, wanted, onDone, onSkip }: { client: JarvisClient; wanted: boolean; onDone: () => void; onSkip: () => void }) {
  const [count, setCount] = useState<number | null>(null);
  const first = useRef<number | null>(null);
  async function refresh() {
    try {
      const next = (await client.connectDevices()).devices.length;
      if (first.current === null) first.current = next;
      setCount(next);
    } catch { /* the panel still works; "Paired" just doesn't appear on its own */ }
  }
  useEffect(() => { void refresh(); }, [client]);
  const paired = count !== null && first.current !== null && count > first.current;
  return <section className="sw-body" aria-labelledby="sw-phone-title">
    <h2 id="sw-phone-title">Connect your phone</h2>
    <p>{wanted ? "You asked to connect your phone." : "Optional."} Install {BRAND.mobileApp} on your phone, then pair it here with a code. You can also do this later in My devices.</p>
    <PhoneAccessPanel client={client} />
    <PairPanel client={client} count={count ?? 0} onPaired={() => void refresh()} />
    {paired && <p role="status"><Chip tone="ok">Paired</Chip> Your phone is connected.</p>}
    <div className="sw-actions">
      {paired && <button className="primary" onClick={onDone}>Continue</button>}
      <button onClick={onSkip}>Skip for now</button>
    </div>
  </section>;
}

/** Step 8. Explained a little at a time: the first topic is open, the rest open on request. */
export function PrivacyStep({ level, onDone }: { level: SetupLevel; onDone: () => void }) {
  const topics = [
    { id: "local", title: "What stays on this PC", body: `${BRAND.assistant} runs on this PC. Your conversations are kept here. It leaves this PC only for things you turn on or ask for, such as a cloud AI, a web search or a download you confirm.` },
    { id: "ask", title: `What ${BRAND.assistant} can do, and when it asks first`, body: `Windows does not show permission pop-ups for ${BRAND.assistant}. Instead ${BRAND.assistant} has a permission mode that you control in Settings, and it asks before anything consequential. Safe: ${MODE_TEXT.safe} Assistant: ${MODE_TEXT.assistant} Advanced: ${MODE_TEXT.advanced}` },
    ...(level === "easy" ? [] : [{ id: "devices", title: "Your phone and other devices", body: "A phone connects only with a one-time code that you create here. Each device gets its own key, and you choose what it may do. You can remove it any time in My devices." }]),
  ];
  const [open, setOpen] = useState<string[]>(["local"]);
  const toggle = (id: string) => setOpen(old => old.includes(id) ? old.filter(item => item !== id) : [...old, id]);
  return <section className="sw-body" aria-labelledby="sw-privacy-title">
    <h2 id="sw-privacy-title">Your privacy, in plain words</h2>
    {topics.map(topic => <div key={topic.id} className="hub-card sw-topic">
      <button className="small-button" aria-expanded={open.includes(topic.id)} aria-controls={`sw-topic-${topic.id}`} onClick={() => toggle(topic.id)}>{topic.title}</button>
      {open.includes(topic.id) && <p id={`sw-topic-${topic.id}`}>{topic.body}</p>}
    </div>)}
    <div className="sw-actions"><button className="primary" onClick={onDone}>I understand</button></div>
  </section>;
}

type Sent = { kind: "idle" } | { kind: "sending" } | { kind: "ok"; reply: string; brain: string } | { kind: "failed"; why: string };

/** Step 9. One real question through the real chat route. Done only when a non-empty answer comes back; never a canned reply. */
export function ChatStep({ client, onDone, onSkip, onChooseAi }: { client: JarvisClient; onDone: () => void; onSkip: () => void; onChooseAi: () => void }) {
  const [text, setText] = useState("What can you help me with on this PC?");
  const [sent, setSent] = useState<Sent>({ kind: "idle" });
  async function send() {
    if (!text.trim()) return;
    setSent({ kind: "sending" });
    try {
      const result = await client.chat(text.trim());
      const reply = typeof result?.reply === "string" ? result.reply.trim() : "";
      if (!reply || result.error) setSent({ kind: "failed", why: result?.error || "No answer came back." });
      else {
        const label = result.brain && typeof (result.brain as { label?: unknown }).label === "string" ? (result.brain as { label: string }).label : "";
        setSent({ kind: "ok", reply, brain: label });
      }
    } catch (error) {
      setSent({ kind: "failed", why: message(error) });
    }
  }
  return <section className="sw-body" aria-labelledby="sw-chat-title">
    <h2 id="sw-chat-title">Say hello to {BRAND.assistant}</h2>
    <label className="sw-field">Your first message
      <input value={text} onChange={event => setText(event.currentTarget.value)} disabled={sent.kind === "sending"} />
    </label>
    <div className="sw-actions">
      <button className="primary" disabled={sent.kind === "sending" || !text.trim()} onClick={() => void send()}>
        {sent.kind === "sending" ? "Waiting for the answer…" : sent.kind === "failed" ? "Try again" : "Send"}</button>
    </div>
    {sent.kind === "sending" && <SlowHint />}
    <div role="status" aria-live="polite">
      {sent.kind === "ok" && <div className="hub-card sw-ok"><p>{sent.reply}</p>
        {sent.brain && <small className="muted">Answered by {sent.brain}.</small>}</div>}
      {sent.kind === "failed" && <div className="hub-card sw-problem">
        <p>{sent.why} {BRAND.assistant} could not answer with an AI just now.</p>
        <p className="muted small">Until an AI is installed, {BRAND.assistant} uses quick commands (Reflex mode): opening apps and setting reminders. Nothing here is a made-up answer.</p>
        <button onClick={onChooseAi}>Choose an AI</button>
      </div>}
    </div>
    <div className="sw-actions">
      {sent.kind === "ok" && <button className="primary" onClick={onDone}>Continue</button>}
      <button onClick={onSkip}>Skip for now</button>
    </div>
  </section>;
}

const TOUR: { section: Section; title: string; text: string; easy: boolean }[] = [
  { section: "chat", title: "Ask Iris", text: `Ask ${BRAND.assistant} anything, or tell it what to do.`, easy: true },
  { section: "ai-hub", title: "AI Hub", text: "See, add or switch your AI models.", easy: false },
  { section: "devices", title: "My devices", text: "Pair a phone or tablet.", easy: false },
  { section: "help", title: BRAND.help, text: "Answers, fixes and guided checks, any time.", easy: true },
];

/** Step 10. The summary is read from the saved state, not assumed. */
export function ReadyStep({ status, level, onFinish }: { status: SetupStatus; level: SetupLevel; onFinish: (open?: Section) => void }) {
  const skipped = STEP_IDS.filter(id => id !== "ready" && status.steps[id] === "skipped");
  const model = status.steps.model === "done" && status.steps.prepare === "done" ? status.facts?.selected_model : undefined;
  const phones = status.facts?.paired_devices ?? 0;
  return <section className="sw-body" aria-labelledby="sw-ready-title">
    <h2 id="sw-ready-title">{BRAND.assistant} is ready</h2>
    <ul className="sw-list">
      <li>{model ? `Your AI: ${model}, on this PC.` : `No AI installed yet: ${BRAND.assistant} uses quick commands (Reflex mode) until you add one in AI Hub.`}</li>
      {status.steps.phone === "done" && phones > 0 && <li>{phones} phone or device connected.</li>}
      {skipped.length > 0 && <li>Skipped: {skipped.map(id => STEP_TITLES[id]).join(", ")}. Finish them any time from Settings, About, Resume setup.</li>}
    </ul>
    <div className="sw-cards">
      {TOUR.filter(card => level !== "easy" || card.easy).map(card => <div key={card.section} className="hub-card sw-tour">
        <strong>{card.title}</strong><p>{card.text}</p>
        <button onClick={() => onFinish(card.section)}>Open {card.title}</button>
      </div>)}
    </div>
    <div className="sw-actions"><button className="primary" onClick={() => onFinish()}>Start using {BRAND.assistant}</button></div>
  </section>;
}
