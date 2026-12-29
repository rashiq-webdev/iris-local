import "./Chat.css";
import { useCallback, useEffect, useRef, useState } from "react";
import type { IrisClient } from "../api";
import { LiveListener, playWav, Recorder } from "../audio";
import { inline } from "../markdown";
import { describeTool } from "../tools";
import { pickVoice } from "../speechVoice";
import type { ChatSessionSummary, Status, TurnResult } from "../types";
import SlowHint from "../ui/SlowHint";
import Visualizer, { type CallStatus } from "../ui/Visualizer";
import { DeepBrainToggle } from "./DeepBrainToggle";
import { currentSteps, StepList, TaskCard } from "./TaskCard";
import { BRAND } from "../branding";
import type { Section } from "../nav";
import { toggleHelpPanel } from "../help";

interface Message {
  id: number;
  from: "you" | "jarvis" | "note";
  text: string;
  spoken?: boolean;
  tools?: string[];
  brain?: string;
  seconds?: number;
  retryText?: string;
  task?: string;
}

const LANGUAGES = [
  { id: "en", label: "English" },
  { id: "ta", label: "Tamil" },
  { id: "auto", label: "Auto" },
];

const DEEP_STORAGE_KEY = "jarvis.chat.deep";

const iconPaths = {
  context: "M3 6h6m4 0h8M3 12h12m4 0h2M3 18h2m4 0h12M9 3v6m6 0v6M5 15v6",
  check: "m5 12 4 4L19 6",
  cross: "m6 6 12 12M18 6 6 18",
  mic: "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0ZM5 10v1a7 7 0 0 0 14 0v-1M12 18v4m-4 0h8",
  stop: "M6 6h12v12H6z",
  send: "M12 20V4m-7 7 7-7 7 7",
  call: "M7 3H4a1 1 0 0 0-1 1c0 9.4 7.6 17 17 17a1 1 0 0 0 1-1v-3l-5-2-2 2a15 15 0 0 1-7-7l2-2z",
  prompt: "m9 6 6 6-6 6",
  shield: "m12 3 8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6zm-4 8 3 3 5-6",
};

function ChatIcon({ name }: { name: keyof typeof iconPaths }) {
  return (
    <svg
      className="chat-icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={iconPaths[name]} />
    </svg>
  );
}

function newChatId(): string {
  const bytes = new Uint8Array(8);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function when(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function IrisCore() {
  return (
    <span className="chat-core" aria-hidden="true">
      <span className="ring chat-core-ring" />
    </span>
  );
}

function IrisByline() {
  return (
    <div className="chat-byline">
      <IrisCore />
      <strong>{BRAND.assistant}</strong>
    </div>
  );
}

function ToolSteps({ tools }: { tools: string[] }) {
  return (
    <div className="chat-tools">
      <div className="chat-tools-heading">
        {tools.length} {tools.length === 1 ? "tool step" : "tool steps"}
      </div>
      <ul className="chat-tool-list" aria-label={`What ${BRAND.assistant} did`}>
        {tools.map((tool, index) => {
          const { label, outcome } = describeTool(tool);
          const done = outcome === "ok";
          return (
            <li key={`${index}:${tool}`} className={`chat-tool ${done ? "chat-tool-ok" : "chat-tool-failed"}`}>
              <span className="chat-tool-mark">
                <ChatIcon name={done ? "check" : "cross"} />
              </span>
              <span>
                {label}
                <span className="sr-only">{done ? " (done)" : " (didn't work or wasn't allowed)"}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** A failed message that is about the AI model itself (none installed, not found, Ollama not answering): the way on is the AI Hub. */
export function isModelProblem(message: string): boolean {
  return /model .{0,60}(not found|not installed|isn't installed)|no such model|no (ai )?model|ollama/i.test(message);
}

// Shown in an empty chat; pressing one only fills the box, so nothing is sent by surprise.
const STARTERS = ["What can you help me with?", "Remind me in 20 minutes to take a break", "How much free space does this PC have?"];

function brainLabel(result: TurnResult): string | undefined {
  const brain = result.brain as { label?: unknown; model?: unknown; brain?: unknown } | undefined;
  for (const name of [brain?.label, brain?.model]) {
    if (typeof name === "string" && name.trim()) return name.trim();
  }
  return brain?.brain === "local" ? "Local" : undefined;
}

export default function Chat({ client, status, onOpen }: {
  client: IrisClient; status: Status | null; onOpen?: (section: Section, tab?: string) => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const [deciding, setDeciding] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [draftReply, setDraftReply] = useState<string | null>(null);
  const [stoppingReply, setStoppingReply] = useState(false);
  const [recording, setRecording] = useState(false);
  const [level, setLevel] = useState(0);
  const [speakReplies, setSpeakReplies] = useState(false);
  const [deep, setDeep] = useState(() => {
    try {
      return window.sessionStorage.getItem(DEEP_STORAGE_KEY) === "true";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      window.sessionStorage.setItem(DEEP_STORAGE_KEY, String(deep));
    } catch {
      // Storage is optional for this view.
    }
  }, [deep]);
  const deepStatus = useCallback(async () => ({ running: (await client.deepBrain()).running }), [client]);
  const [lang, setLang] = useState("en");
  const recorder = useRef<Recorder | null>(null);
  const live = useRef<LiveListener | null>(null);
  const [inCall, setInCall] = useState(false);
  const [callState, setCallState] = useState<CallStatus>("");
  const micLevel = useRef(0);
  const playbackLevel = useRef<() => number>(() => 0);
  const readCallLevel = useRef((source: "mic" | "playback") => source === "mic" ? micLevel.current : playbackLevel.current());
  const stopAudio = useRef<() => void>(() => {});
  // Only ask about approvals from this call's own request.
  const answering = useRef<{ id: string; tries: number } | null>(null);
  const askedFor = useRef("");
  const turnInFlight = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const counter = useRef(0);
  // Chat history (kept on this PC): this chat's id travels with every request; an opened old chat is made the model's
  // memory just before the next message is sent.
  const chatId = useRef(newChatId());
  const pendingResume = useRef<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [historyOn, setHistoryOn] = useState(true);
  const [historyNote, setHistoryNote] = useState("");
  const [search, setSearch] = useState("");
  const [confirming, setConfirming] = useState("");

  async function loadHistory() {
    try {
      const list = await client.chatSessions();
      setSessions(list.sessions);
      setHistoryOn(list.enabled);
      setHistoryNote("");
    } catch (error) {
      setHistoryNote(error instanceof Error ? error.message : String(error));
    }
  }

  function toggleHistory() {
    const open = !historyOpen;
    setHistoryOpen(open);
    setConfirming("");
    if (open) void loadHistory();
  }

  async function openSession(id: string) {
    if (waiting || recording || inCall) return;
    try {
      const session = await client.chatSession(id);
      counter.current = 0;
      setMessages(session.messages.map((message) => ({
        id: ++counter.current, from: message.from, text: message.text, spoken: message.spoken, tools: message.tools,
        brain: message.brain, seconds: message.seconds, task: message.task,
      })));
      chatId.current = session.id;
      pendingResume.current = session.id;
      setHistoryNote("");
      // In a narrow window the list sits above the conversation: close it so the opened chat is what you see.
      if (window.matchMedia?.("(max-width: 1099px)").matches) setHistoryOpen(false);
    } catch (error) {
      setHistoryNote(error instanceof Error ? error.message : String(error));
    }
  }

  function newChat() {
    if (waiting || recording || inCall) return;
    chatId.current = newChatId();
    pendingResume.current = null;
    counter.current = 0;
    setMessages([]);
  }

  async function removeSession(id: string) {
    if (confirming !== id) return setConfirming(id);
    setConfirming("");
    try {
      await client.deleteChat(id);
      if (chatId.current === id) newChat();
      await loadHistory();
    } catch (error) {
      setHistoryNote(error instanceof Error ? error.message : String(error));
    }
  }

  async function removeAll() {
    if (confirming !== "all") return setConfirming("all");
    setConfirming("");
    try {
      await client.deleteAllChats();
      newChat();
      await loadHistory();
    } catch (error) {
      setHistoryNote(error instanceof Error ? error.message : String(error));
    }
  }

  useEffect(() => {
    // WebView2 can return a Promise. Keep the effect's return value empty.
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, waiting, draftReply]);
  useEffect(() => () => {
    stopAudio.current();
    void live.current?.stop();
  }, []);

  function say(words: string): Promise<void> {
    return new Promise((resolve) => {
      const synth = window.speechSynthesis;
      if (!synth) return resolve();
      const picked = pickVoice(synth.getVoices(), lang === "ta" ? "ta-IN" : "en-US", status?.local_only_mode === true);
      if (!picked.allowed) return resolve();  // strict local-only mode and no on-device voice: no online voice
      const timer = setTimeout(resolve, 15_000);
      const done = () => {
        clearTimeout(timer);
        setTimeout(resolve, 300);  // Let the last word's echo fade.
      };
      const utterance = new SpeechSynthesisUtterance(words);
      utterance.lang = lang === "ta" ? "ta-IN" : "en-US";
      if (picked.voice) utterance.voice = picked.voice as SpeechSynthesisVoice;
      utterance.onend = done;
      utterance.onerror = done;
      synth.cancel();
      synth.speak(utterance);
    });
  }

  useEffect(() => {
    const pending = status?.pending ?? null;
    const listener = live.current;
    if (!inCall || !listener) return;
    if (pending && turnInFlight.current && askedFor.current !== pending.id) {
      askedFor.current = pending.id;
      const asking = { id: pending.id, tries: 0 };
      answering.current = asking;
      setCallState("Asking you…");
      const first = pending.summary.split("\n")[0].slice(0, 200);
      void say(`${BRAND.assistant} needs your approval: ${first}. Say yes or no.`).then(() => {
        if (answering.current !== asking || live.current !== listener) return;
        listener.resume();
        setCallState("Say yes or no…");
      });
    } else if (!pending && answering.current) {
      answering.current = null;
      if (turnInFlight.current) {
        listener.pause();
        setCallState("Thinking…");
      }
    }
  }, [status?.pending?.id, inCall]);  // eslint-disable-line react-hooks/exhaustive-deps

  async function answerByVoice(pcm: ArrayBuffer, asking: { id: string; tries: number }, listener: LiveListener) {
    setCallState("Checking your answer…");
    try {
      const result = await client.approveVoice(pcm, asking.id, lang);
      if (result.answer) {
        answering.current = null;
        add({ from: "note", text: result.answer === "yes" ? "You said yes: allowed." : "You said no: denied." });
        setCallState("Thinking…");
        return;
      }
      if (result.why === "unclear" && asking.tries < 1 && answering.current === asking) {
        asking.tries += 1;
        setCallState("Asking you…");
        await say("Please say yes or no.");
        if (answering.current === asking && live.current === listener) {
          listener.resume();
          setCallState("Say yes or no…");
        }
        return;
      }
      answering.current = null;
      add({ from: "note", text: `${result.note || "I couldn't tell."} Use Allow or Deny.` });
    } catch (error) {
      answering.current = null;
      add({ from: "note", text: error instanceof Error ? error.message : String(error) });
    }
    setCallState("Waiting for your approval…");
  }

  async function decide(allow: boolean) {
    const pending = status?.pending;
    if (!pending || deciding) return;
    setDeciding(true);
    try {
      await client.approve(pending.id, allow);
    } catch (error) {
      add({ from: "note", text: error instanceof Error ? error.message : String(error) });
    } finally {
      setDeciding(false);
    }
  }

  function add(message: Omit<Message, "id">) {
    const id = ++counter.current;
    setMessages((list) => [...list, { ...message, id }]);
  }

  async function play(result: TurnResult, listener?: LiveListener) {
    if (!result.audio || (listener && live.current !== listener)) return;
    const first = playWav(result.audio, Boolean(listener));
    stopAudio.current = first.stop;
    if (listener) {
      playbackLevel.current = first.readLevel;
      setCallState("Speaking…");
    }
    const rest = result.more_audio ? client.moreAudio(result.more_audio) : Promise.resolve("");
    await first.done;
    if (listener && live.current === listener) {
      playbackLevel.current = () => 0;
      setCallState("Thinking…");
    }
    const more = await rest;
    if (more && (!listener || live.current === listener)) {
      const second = playWav(more, Boolean(listener));
      stopAudio.current = second.stop;
      if (listener) {
        playbackLevel.current = second.readLevel;
        setCallState("Speaking…");
      }
      await second.done;
    }
  }

  function show(result: TurnResult, spoken: boolean, quietNoise = false, listener?: LiveListener): Promise<void> {
    if (result.ignored || (!result.reply && !result.heard)) {
      const noise = ["background voice or noise", "no speech", "no clear speech"].includes(result.ignored ?? "");
      if (!(quietNoise && noise)) {
        add({ from: "note", text: result.note ?? `Not sent to ${BRAND.assistant}: ${result.ignored ?? "nothing heard"}.` });
      } else if (result.ignored === "background voice or noise" && (result.speech_seconds ?? 0) >= 0.6) {
        add({ from: "note", text: "Didn't catch that (it was too quiet). Say it again, a little closer." });
      }
      return Promise.resolve();
    }
    if (spoken && result.heard) add({ from: "you", text: result.heard, spoken: true });
    add({
      from: "jarvis",
      text: result.reply,
      tools: result.tools,
      brain: brainLabel(result),
      seconds: result.seconds,
      task: result.task || undefined,
    });
    return play(result, listener);
  }

  async function toggleCall() {
    if (inCall) {
      const listener = live.current;
      live.current = null;
      stopAudio.current();
      setInCall(false);
      setCallState("");
      setLevel(0);
      micLevel.current = 0;
      playbackLevel.current = () => 0;
      await listener?.stop();
      return;
    }
    const listener = new LiveListener(async (pcm) => {
      listener.pause();
      const asking = answering.current;
      if (asking) {
        await answerByVoice(pcm, asking, listener);
        return;
      }
      turnInFlight.current = true;
      setCallState("Thinking…");
      setWaiting(true);
      try {
        if (pendingResume.current) await resumeFirst();
        const result = await client.voice(pcm, lang, chatId.current);
        setWaiting(false);
        await show(result, true, true, listener);
      } catch (error) {
        add({ from: "note", text: error instanceof Error ? error.message : String(error) });
      } finally {
        turnInFlight.current = false;
        answering.current = null;
        setWaiting(false);
        if (live.current === listener) {
          playbackLevel.current = () => 0;
          listener.resume();
          setCallState("Listening…");
        }
      }
    }, (value) => {
      if (live.current === listener) micLevel.current = value;
    });
    try {
      await listener.start();
      live.current = listener;
      setInCall(true);
      setCallState("Listening…");
    } catch (error) {
      add({
        from: "note",
        text: `Can't start the call: ${error instanceof Error ? error.message : String(error)} (also check Windows Settings > Privacy & security > Microphone).`,
      });
    }
  }

  async function resumeFirst() {
    const id = pendingResume.current;
    if (!id) return;
    pendingResume.current = null;
    try {
      await client.resumeChat(id);
    } catch {
      // The reply still works; Iris just won't remember the old chat.
    }
  }

  async function send(retryText?: string) {
    const command = retryText ?? text.trim();
    if (!command || waiting || stoppingReply || recording) return;
    if (retryText === undefined) setText("");
    add({ from: "you", text: command });
    setWaiting(true);
    setDraftReply("");
    try {
      if (pendingResume.current) await resumeFirst();
      const result = await client.chatStream(command, {
        speak: speakReplies,
        lang,
        chatId: chatId.current,
        ...(deep ? { brain: "deep" as const } : {}),
      }, (event) => {
        if (event.type === "text") setDraftReply((draft) => (draft ?? "") + event.text);
        if (event.type === "reset") setDraftReply("");
      });
      void show(result, false);
    } catch (error) {
      add({ from: "note", text: error instanceof Error ? error.message : String(error), retryText: command });
    } finally {
      setDraftReply(null);
      setWaiting(false);
    }
  }

  async function stopReply() {
    if (draftReply === null || stoppingReply) return;
    setStoppingReply(true);
    try {
      await client.stopChat();
    } catch (error) {
      add({ from: "note", text: error instanceof Error ? error.message : String(error) });
    } finally {
      setStoppingReply(false);
    }
  }

  async function toggleMic() {
    if (recording) {
      setRecording(false);
      setLevel(0);
      const pcm = (await recorder.current?.stop()) ?? new ArrayBuffer(0);
      recorder.current = null;
      if (pcm.byteLength < 3200) {
        add({ from: "note", text: "That was too short to hear anything." });
        return;
      }
      setWaiting(true);
      try {
        if (pendingResume.current) await resumeFirst();
        show(await client.voice(pcm, lang, chatId.current), true);
      } catch (error) {
        add({ from: "note", text: error instanceof Error ? error.message : String(error) });
      } finally {
        setWaiting(false);
      }
      return;
    }
    stopAudio.current();
    const next = new Recorder(setLevel, () => void toggleMic());
    try {
      await next.start();
      recorder.current = next;
      setRecording(true);
    } catch (error) {
      add({
        from: "note",
        text: error instanceof Error ? error.message : String(error),
      });
    }
  }

  const shownSessions = sessions.filter((item) => item.title.toLowerCase().includes(search.trim().toLowerCase()));
  // The approval is shown whenever one is waiting, not only while this chat waits for its own answer: a request from the phone,
  // Quick ask or a background task used to leave this screen silent.
  const approval = status?.pending ? (
    <div className="chat-approval" role="group" aria-label="Approval needed">
      <div className="chat-approval-head">
        <ChatIcon name="shield" />
        <strong>{BRAND.assistant} is asking first</strong>
        <span className="chat-badge">Waiting for you</span>
      </div>
      <div className="chat-text">
        {/* All of it: the first line alone does not say what is being allowed. */}
        {status.pending.summary}
        {inCall ? " (say yes or no, or press a button)" : ""}
      </div>
      <div className="chat-actions">
        <button type="button" className="primary chat-small-button" disabled={deciding} onClick={() => void decide(true)}>Allow once</button>
        <button type="button" className="chat-small-button" disabled={deciding} onClick={() => void decide(false)}>Deny</button>
      </div>
    </div>
  ) : null;

  return (
    <div className="chat-view">
      <header className="chat-header">
        <div className="chat-title">
          <h1>Ask {BRAND.assistant}</h1>
          <p>{status?.cloud?.on ? `Cloud brain on: ${status.cloud.label ?? status.cloud.vendor ?? "provider"}` : "Running on this PC"}{status?.mode ? ` · ${status.mode} mode` : ""}</p>
        </div>
        <div className="chat-header-actions">
          <span className="chat-quick-pill">Quick ask: Ctrl+Alt+J</span>
          <button type="button" className="chat-small-button" onClick={newChat} disabled={waiting || recording || inCall}>New chat</button>
          <button type="button" className="chat-small-button" aria-expanded={historyOpen} onClick={toggleHistory}>History</button>
        </div>
      </header>

      <div className="chat-layout" data-history={historyOpen ? "open" : undefined}>
        <div className="chat-conversation">
          <div className="chat-transcript" aria-live="polite">
            {messages.length === 0 && (
              <div className="chat-empty">
                <IrisCore />
                <p>
                  Type a question below, or press the microphone and talk. {BRAND.assistant} asks you first before anything
                  important, such as sending or deleting.
                </p>
                <div className="chat-starters" aria-label="Examples to try">
                  {STARTERS.map((starter) => (
                    <button key={starter} type="button" className="chat-starter" disabled={recording}
                            onClick={() => { setText(starter); input.current?.focus(); }}>
                      {starter}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((message, index) => (
              <div key={message.id} className={`chat-turn chat-turn-${message.from}`}>
                {message.from === "you" && <div className="chat-author">You</div>}
                {message.from === "jarvis" && <IrisByline />}
                <div className={`bubble chat-bubble chat-bubble-${message.from}`}>
                  {!!message.tools?.length && <ToolSteps tools={message.tools} />}
                  <div className="chat-text">{message.from === "jarvis" ? inline(message.text) : message.text}</div>
                  {(message.spoken || message.brain || (!!message.tools?.length && message.seconds !== undefined)) && (
                    <div className="meta chat-meta">
                      {message.spoken && <span>spoken</span>}
                      {message.brain && <span className="chat-brain-name">{message.brain}</span>}
                      {message.seconds !== undefined && <span>{message.seconds}s</span>}
                    </div>
                  )}
                  {message.task && <TaskCard client={client} id={message.task} onRetried={(task) =>
                    setMessages((list) => list.map((item) => item.id === message.id ? { ...item, task } : item))} />}
                  {message.retryText !== undefined && index === messages.length - 1 && (
                    <div className="chat-actions">
                      <button
                        type="button"
                        className="chat-small-button"
                        disabled={waiting || stoppingReply || recording}
                        onClick={() => void send(message.retryText)}
                      >
                        Retry
                      </button>
                      {onOpen && isModelProblem(message.text) && (
                        <button type="button" className="chat-small-button" onClick={() => onOpen("ai-hub")}>Check the AI model</button>
                      )}
                      <button type="button" className="chat-small-button" onClick={toggleHelpPanel}>Get help</button>
                    </div>
                  )}
                </div>
              </div>
            ))}

            {waiting && (
              <div className="chat-turn chat-turn-jarvis">
                <IrisByline />
                <div className={`bubble chat-bubble chat-bubble-jarvis${draftReply ? "" : " chat-thinking"}`}>
                  {draftReply !== null && (
                    <div className="chat-text" aria-live="polite">{draftReply || (status?.pending ? "" : "Working…")}</div>
                  )}
                  {approval ?? (draftReply === null && (
                    <div className="chat-text">Working…</div>
                  ))}
                  {draftReply !== null && (
                    <button type="button" className="chat-small-button" disabled={stoppingReply} onClick={() => void stopReply()}>
                      Stop
                    </button>
                  )}
                  <StepList steps={currentSteps(status, messages.filter((item) => item.from === "you").at(-1)?.text)} />
                  {!draftReply && !status?.pending && <SlowHint />}
                </div>
              </div>
            )}
            {!waiting && approval && (
              <div className="chat-turn chat-turn-jarvis">
                <IrisByline />
                <div className="bubble chat-bubble chat-bubble-jarvis">{approval}</div>
              </div>
            )}
            <div className="chat-end" ref={end} />
          </div>

          {inCall && <Visualizer inCall={inCall} status={callState} readLevel={readCallLevel.current} />}

          <form
            className="chat-composer"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <div className="chat-input-row">
              <ChatIcon name="prompt" />
              <textarea
                ref={input}
                aria-label={`Message ${BRAND.assistant}`}
                data-tour="chat-input"
                value={text}
                rows={2}
                placeholder={inCall ? `In a call · ${callState}` : recording ? "Listening… press ■ to send" : `Message ${BRAND.assistant}`}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void send();
                  }
                }}
                disabled={recording}
              />
            </div>
            <div className="chat-composer-bar">
              <button
                type="button"
                className="chat-mic"
                data-tour="chat-mic"
                onClick={() => void toggleMic()}
                disabled={(waiting && !recording) || inCall}
                aria-pressed={recording}
                aria-label={recording ? "Stop and send" : `Talk to ${BRAND.assistant}`}
                title={recording ? "Stop and send" : `Talk to ${BRAND.assistant}`}
                style={recording ? { boxShadow: `0 0 0 ${2 + Math.round(level * 10)}px var(--danger-tint)` } : undefined}
              >
                <ChatIcon name={recording ? "stop" : "mic"} />
              </button>
              <kbd className="chat-shortcut" aria-hidden="true">↵ Enter</kbd>
              <button
                type="submit"
                className="chat-send"
                data-tour="chat-send"
                aria-label="Send"
                title="Send"
                disabled={!text.trim() || waiting || stoppingReply || recording}
              >
                <ChatIcon name="send" />
                <span className="chat-send-label" aria-hidden="true">Send</span>
              </button>
            </div>
          </form>
        </div>

        <aside className="chat-context" aria-label="Context">
          <h2><ChatIcon name="context" />Context</h2>
          {historyOpen && (
            <div className="chat-context-section chat-history" aria-label="Chat history">
              <h3>Earlier chats</h3>
              {!historyOn && <p className="chat-history-note">Chat history is switched off, so new chats are not kept.</p>}
              {historyNote && <p className="chat-history-note" role="alert">{historyNote}</p>}
              <input
                type="search"
                className="field"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search chats"
                aria-label="Search chats"
              />
              <ul className="chat-history-list">
                {shownSessions.map((item) => (
                  <li key={item.id} className={item.id === chatId.current ? "chat-history-current" : ""}>
                    <button type="button" className="chat-history-open" onClick={() => void openSession(item.id)} title="Open and continue this chat">
                      <strong>{item.title}</strong>
                      <span className="meta">{when(item.updated)} · {item.count} messages</span>
                    </button>
                    <button type="button" className="chat-small-button" onClick={() => void removeSession(item.id)} aria-label={`Delete chat ${item.title}`}>
                      {confirming === item.id ? "Really delete?" : "Delete"}
                    </button>
                  </li>
                ))}
              </ul>
              {sessions.length === 0 && !historyNote && (
                <p className="chat-history-note">No saved chats yet. Your chats appear here after you send a message.</p>
              )}
              {sessions.length > 0 && shownSessions.length === 0 && (
                <p className="chat-history-note" role="status">
                  No chat has "{search.trim()}" in its name.{" "}
                  <button type="button" className="chat-small-button" onClick={() => setSearch("")}>Show all chats</button>
                </p>
              )}
              {sessions.length > 0 && (
                <button type="button" className="chat-small-button" onClick={() => void removeAll()}>
                  {confirming === "all" ? "Really delete ALL chats?" : "Delete all chats"}
                </button>
              )}
              <p className="chat-history-note">Kept only on this PC. Open one, then send a message to carry on.</p>
            </div>
          )}
          <div className="chat-context-section">
            <h3>Deep brain (optional)</h3>
            <div className="chat-context-inset">
              <DeepBrainToggle selected={deep} onChange={setDeep} getStatus={deepStatus}
                               onOpenModels={onOpen ? () => onOpen("ai-hub", "brains") : undefined} />
            </div>
          </div>
          <div className="chat-context-section">
            <h3>Hands-free voice</h3>
            <button
              type="button"
              className="chat-call"
              onClick={() => void toggleCall()}
              disabled={recording || draftReply !== null}
              aria-pressed={inCall}
              title={`Talk hands-free: every sentence goes to ${BRAND.assistant} and the reply is spoken`}
            >
              <ChatIcon name="call" />
              {inCall ? "End call" : "Live call"}
            </button>
          </div>
          <div className="chat-context-section">
            <h3>Voice and language</h3>
            <div className="chat-context-inset chat-voice-settings">
              <label className="toggle chat-speech-toggle">
                <input type="checkbox" checked={speakReplies} onChange={(event) => setSpeakReplies(event.target.checked)} />
                Speak replies
              </label>
              <label className="chat-language">
                Language
                <select value={lang} onChange={(event) => setLang(event.target.value)} aria-label="Language">
                  {LANGUAGES.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                </select>
              </label>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}
