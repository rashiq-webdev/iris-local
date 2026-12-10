import "./AiHub.css";
import "./ModelStep.css";
import "./SetupWizard.css";
import { useEffect, useRef, useState } from "react";
import type { JarvisClient } from "../api";
import type { Section } from "../nav";
import {
  changeSetup, localStatus, STEP_IDS, writeLegacyLiveStep, writeLegacyModelStep, LEVELS,
  type Intent, type SetupLevel, type SetupStatus, type StepId, type StepState,
} from "../onboardingApi";
import ModelStep from "./ModelStep";
import PrepareStep from "./setup/PrepareStep";
import VoiceStep, { type Meter } from "./setup/VoiceStep";
import { ChatStep, CheckStep, IntentStep, PhoneStep, PrivacyStep, ReadyStep, STEP_TITLES, WelcomeStep } from "./setup/Steps";
import { BRAND } from "../branding";
import { EyeGlyph } from "../nav";

const LEVEL_NAME: Record<SetupLevel, string> = { easy: "Easy", standard: "Standard", advanced: "Advanced" };

/** Iris Setup: the ten Windows steps (docs/onboarding/WINDOWS_FLOW.md) inside the first-run shell. Progress is saved on the
 *  server after every step (`initial` = null: the server has no setup state, so progress is kept in memory and in the
 *  two old WebView flags only). Every step except the explanation screens can be skipped and none needs a terminal. */
export default function SetupWizard({ client, initial, onFinish, openMeter }: {
  client: JarvisClient;
  initial: SetupStatus | null;
  /** Setup ended; `open` is the section the person chose from the tour. */
  onFinish: (open?: Section) => void;
  /** Test hook: replaces the microphone. */
  openMeter?: () => Promise<Meter>;
}) {
  const offline = initial === null;
  const [status, setStatus] = useState<SetupStatus>(initial ?? localStatus());
  const [index, setIndex] = useState(() => {
    const at = STEP_IDS.indexOf(status.resume_at ?? "welcome");
    return at < 0 ? 0 : at;
  });
  const [saveNote, setSaveNote] = useState("");
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const body = useRef<HTMLDivElement>(null);
  const first = useRef(true);
  const current = STEP_IDS[index];

  useEffect(() => {
    if (first.current) { first.current = false; return; }
    body.current?.focus();  // a new step: keyboard and screen-reader users land at its start
  }, [index]);

  // Changes the person made that the server has not answered yet: an older response must not undo them.
  const local = useRef<Partial<Record<StepId, StepState>>>({});
  const inflight = useRef(0);

  /** Saves in order; a failed save never blocks the person. */
  function save(change: Parameters<typeof changeSetup>[1]) {
    if (offline) return;
    inflight.current += 1;
    const settle = (next: SetupStatus | null) => {
      inflight.current -= 1;
      const quiet = inflight.current === 0;
      if (quiet) local.current = {};
      if (next) setStatus(old => quiet ? next : { ...next, level: old.level, intents: old.intents, steps: { ...next.steps, ...local.current } });
      setSaveNote(next ? "" : "Couldn't save your progress just now. Setup still works; it may start earlier next time.");
    };
    queue.current = queue.current.then(() => changeSetup(client, change)).then(settle, () => settle(null));
  }

  function mark(id: StepId, state: StepState) {
    local.current[id] = state;
    setStatus(old => ({ ...old, steps: { ...old.steps, [id]: state } }));
    save({ op: "step", id, state });
    if (offline) {
      if (id === "model" && state !== "pending") writeLegacyModelStep();
      if (id === "voice" && state !== "pending") writeLegacyLiveStep();
    }
  }

  const wants = (intent: Intent, intents = status.intents) => intents.length === 0 || intents.includes(intent);
  /** Voice and phone are skipped for someone who picked what they need and left them out; nothing else changes. */
  const autoSkip = (id: StepId, intents = status.intents) =>
    (id === "voice" && !wants("voice", intents)) || (id === "phone" && !wants("phone", intents));

  function moveTo(target: number, intents = status.intents) {
    let at = target;
    while (at < STEP_IDS.length - 1 && autoSkip(STEP_IDS[at], intents)) {
      if (status.steps[STEP_IDS[at]] === "pending") mark(STEP_IDS[at], "skipped");
      at += 1;
    }
    setIndex(at);
  }
  function advance(id: StepId, state: StepState = "done", intents = status.intents) {
    mark(id, state);
    moveTo(STEP_IDS.indexOf(id) + 1, intents);
  }
  function back() {
    let at = index - 1;
    while (at > 0 && autoSkip(STEP_IDS[at])) at -= 1;
    setIndex(Math.max(0, at));
  }

  function setLevel(level: SetupLevel) {
    setStatus(old => ({ ...old, level }));
    save({ op: "level", level });
  }
  function saveIntents(intents: Intent[]) {
    setStatus(old => ({ ...old, intents }));
    save({ op: "intents", intents });
    advance("intent", "done", intents);
  }

  function finish(open?: Section) {
    mark("ready", "done");
    save({ op: "complete" });
    writeLegacyModelStep();
    writeLegacyLiveStep();
    // The save queue finishes in the background; the app opens straight away.
    onFinish(open);
  }

  const level = status.level;
  const steps = status.steps;
  return <div className="sw" data-level={level}>
    <aside className="sw-rail">
      <div className="sw-brand">
        <EyeGlyph size={32} />
        <div className="sw-brand-text">
          <span className="sw-brand-name">{BRAND.product}</span>
          <span className="sw-brand-tag">Private AI on your computer</span>
        </div>
      </div>
      <ol className="sw-steps" aria-label="Setup steps">
        {STEP_IDS.map((id, at) => <li key={id} aria-current={at === index ? "step" : undefined}
          data-state={at === index ? "current" : steps[id]} title={`${STEP_TITLES[id]}${steps[id] === "skipped" ? " (skipped)" : ""}`}>
          <span className="sw-sr">{STEP_TITLES[id]}: {at === index ? "current" : steps[id]}</span>
          <span className="sw-rail-label" aria-hidden="true">{at + 1} {STEP_TITLES[id]}</span>
          {at !== index && (steps[id] === "done" || steps[id] === "skipped") &&
            <span className="sw-rail-state" aria-hidden="true">{steps[id] === "done" ? "Done" : "Skipped"}</span>}
        </li>)}
      </ol>
    </aside>
    <div className="sw-main">
    <header className="sw-head">
      <strong>{BRAND.setup}</strong>
      <span className="muted small" aria-label={`Setup level: ${LEVEL_NAME[level]}`}>{LEVEL_NAME[level]}</span>
      <span className="muted small">Step {index + 1} of {STEP_IDS.length}: {STEP_TITLES[current]}</span>
    </header>
    <div ref={body} tabIndex={-1} className="sw-stage">
      {current === "welcome" && <WelcomeStep level={level} onLevel={setLevel} onStart={() => advance("welcome")} />}
      {current === "intent" && <IntentStep intents={status.intents} onSave={saveIntents} onSkip={() => advance("intent", "skipped")} />}
      {current === "check" && <CheckStep client={client} level={level} onDone={() => advance("check")} />}
      {current === "model" && <ModelStep client={client}
        onDone={next => {
          if (next === "ai-hub") return onFinish("ai-hub");  // leaves setup as it is; it resumes at this step next time
          mark("model", "skipped"); mark("prepare", "skipped"); moveTo(STEP_IDS.indexOf("prepare") + 1);
        }}
        wizard={{
          level, intents: status.intents,
          onStarted: () => { mark("model", "done"); setIndex(STEP_IDS.indexOf("prepare")); },
          onInstalled: () => { mark("model", "done"); mark("prepare", "done"); moveTo(STEP_IDS.indexOf("prepare") + 1); },
        }} />}
      {current === "prepare" && <PrepareStep client={client}
        onDone={() => advance("prepare")}
        onChooseAnother={() => { mark("model", "pending"); mark("prepare", "pending"); setIndex(STEP_IDS.indexOf("model")); }}
        onSkip={() => advance("prepare", "skipped")} />}
      {current === "voice" && <VoiceStep client={client} wanted={status.intents.includes("voice")} open={openMeter}
        onDone={() => advance("voice")} onSkip={() => advance("voice", "skipped")} />}
      {current === "phone" && <PhoneStep client={client} wanted={status.intents.includes("phone")}
        onDone={() => advance("phone")} onSkip={() => advance("phone", "skipped")} />}
      {current === "privacy" && <PrivacyStep level={level} onDone={() => advance("privacy")} />}
      {current === "chat" && <ChatStep client={client} onDone={() => advance("chat")} onSkip={() => advance("chat", "skipped")}
        onChooseAi={() => { mark("model", "pending"); mark("prepare", "pending"); setIndex(STEP_IDS.indexOf("model")); }} />}
      {current === "ready" && <ReadyStep status={status} level={level} onFinish={finish} />}
    </div>
    {saveNote && <p className="muted small" role="status">{saveNote}</p>}
    {index > 0 && current !== "ready" && <div className="sw-nav"><button className="small-button" onClick={back}>Back</button></div>}
    <p className="fine">Levels: {LEVELS.map(item => LEVEL_NAME[item]).join(", ")} only change how much {BRAND.setup} shows, never what {BRAND.assistant} may do. Cloud is off unless you add a key, and a model download only starts when you confirm it.</p>
    </div>
  </div>;
}
