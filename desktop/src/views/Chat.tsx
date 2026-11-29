import { useEffect, useRef, useState, useCallback } from "react";
import { DeepBrainToggle } from "./DeepBrainToggle";
import type { JarvisClient } from "../api";
import { LiveListener, playWav, Recorder } from "../audio";
import { inline } from "../markdown";
import { describeTool } from "../tools";
import type { Status, TurnResult } from "../types";
import Visualizer, { type CallStatus } from "../ui/Visualizer";

interface Message {
  id: number;
  from: "you" | "jarvis" | "note";
  text: string;
  spoken?: boolean;
  tools?: string[];
  brain?: string;
  seconds?: number;
  retryText?: string;
}

const LANGUAGES = [
  { id: "en", label: "English" },
  { id: "ta", label: "Tamil" },
  { id: "auto", label: "Auto" },
];

const DEEP_STORAGE_KEY = "jarvis.chat.deep";

function brainLabel(result: TurnResult): string | undefined {
  const brain = result.brain as { label?: unknown; model?: unknown; brain?: unknown } | undefined;
  for (const name of [brain?.label, brain?.model]) {
    if (typeof name === "string" && name.trim()) return name.trim();
  }
  return brain?.brain === "local" ? "Local" : undefined;  // as before: a local reply without a model name
}

export default function Chat({ client, status }: { client: JarvisClient; status: Status | null }) {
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
      // The toggle still works for this view when storage is unavailable.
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
  // Spoken approvals in a Live call: the approval being answered by voice, the one already asked about (each is
  // asked once), and whether this call's own request is in flight (only then is a waiting approval ours).
  const answering = useRef<{ id: string; tries: number } | null>(null);
  const askedFor = useRef("");
  const turnInFlight = useRef(false);
  const end = useRef<HTMLDivElement>(null);
  const counter = useRef(0);

  useEffect(() => {
    // A block body on purpose: newer WebView2 returns a Promise from scrollIntoView, and an effect must return
    // nothing or a cleanup function (returning the Promise crashed the window on the first reply).
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, waiting, draftReply]);
  useEffect(() => () => {
    stopAudio.current();
    void live.current?.stop();
  }, []);

  /** Say something with Windows' own voice (offline); resolves when it has finished (or after 15 s). */
  function say(words: string): Promise<void> {
    return new Promise((resolve) => {
      const synth = window.speechSynthesis;
      if (!synth) return resolve();
      const timer = setTimeout(resolve, 15_000);
      const done = () => {
        clearTimeout(timer);
        setTimeout(resolve, 300);  // the room's echo of the last word dies down before listening again
      };
      const utterance = new SpeechSynthesisUtterance(words);
      utterance.lang = lang === "ta" ? "ta-IN" : "en-US";
      utterance.onend = done;
      utterance.onerror = done;
      synth.cancel();
      synth.speak(utterance);
    });
  }

  // A request of this Live call is waiting for an approval: ask out loud, then listen for "yes" or "no". The
  // listener stays paused while the question is spoken and its detector is reset after, so the question's own
  // words never answer it. Answered with a button instead: stop listening for it.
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
      void say(`Jarvis needs your approval: ${first}. Say yes or no.`).then(() => {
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
    if (!pending) return;
    try {
      await client.approve(pending.id, allow);
    } catch (error) {
      add({ from: "note", text: error instanceof Error ? error.message : String(error) });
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
      if (!(quietNoise && noise)) add({ from: "note", text: result.note ?? `Not sent to Jarvis: ${result.ignored ?? "nothing heard"}.` });
      // In a call, room sounds stay quiet, but something as long as a sentence that was only too soft is said.
      else if (result.ignored === "background voice or noise" && (result.speech_seconds ?? 0) >= 0.6)
        add({ from: "note", text: "Didn't catch that (it was too quiet). Say it again, a little closer." });
      return Promise.resolve();
    }
    if (spoken && result.heard) add({ from: "you", text: result.heard, spoken: true });
    add({
      from: "jarvis",
      text: result.reply,
      tools: result.tools,
      brain: brainLabel(result),
      seconds: result.seconds,
    });
    return play(result, listener);
  }

  /** Live call: listen hands-free; each sentence goes to Jarvis, the reply is spoken, then it listens again. */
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
      if (asking) {  // an answer to the approval that was asked out loud, not a new request
        await answerByVoice(pcm, asking, listener);
        return;
      }
      turnInFlight.current = true;
      setCallState("Thinking…");
      setWaiting(true);
      try {
        const result = await client.voice(pcm, lang);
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

  async function send(retryText?: string) {
    const command = retryText ?? text.trim();
    if (!command || waiting || stoppingReply || recording) return;
    if (retryText === undefined) setText("");
    add({ from: "you", text: command });
    setWaiting(true);
    setDraftReply("");
    try {
      const result = await client.chatStream(command, { speak: speakReplies, lang, ...(deep ? { brain: "deep" as const } : {}) }, (event) => {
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
        show(await client.voice(pcm, lang), true);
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
        text: `Can't use the microphone: ${error instanceof Error ? error.message : String(error)} (also check Windows Settings > Privacy & security > Microphone).`,
      });
    }
  }

  const steps = status?.busy ? status.steps.slice(-4) : [];

  return (
    <div className="chat">
      <header className="topbar">
        <h1>Chat</h1>
        <div className="badges">
          <label className="toggle">
            <input type="checkbox" checked={speakReplies} onChange={(event) => setSpeakReplies(event.target.checked)} />
            Speak replies
          </label>
          <DeepBrainToggle selected={deep} onChange={setDeep} getStatus={deepStatus} />
          <select value={lang} onChange={(event) => setLang(event.target.value)} aria-label="Language">
            {LANGUAGES.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      </header>

      <div className="transcript" aria-live="polite">
        {messages.length === 0 && (
          <p className="muted empty">
            Ask anything, or press the microphone and talk. Jarvis asks you first before anything consequential, here
            and on your phone.
          </p>
        )}
        {messages.map((message, index) => (
          <div key={message.id} className={`bubble ${message.from}`}>
            <div className="text">{message.from === "jarvis" ? inline(message.text) : message.text}</div>
            {message.retryText !== undefined && index === messages.length - 1 && (
              <button
                type="button"
                className="small-button"
                disabled={waiting || stoppingReply || recording}
                onClick={() => void send(message.retryText)}
              >
                Retry
              </button>
            )}
            {(message.tools?.length || message.brain || message.spoken) && (
              <div className="meta">
                {message.spoken && <span>spoken</span>}
                {message.brain && <span>{message.brain}</span>}
                {message.seconds !== undefined && <span>{message.seconds}s</span>}
                {message.tools && message.tools.length > 0 && (
                  <ul className="tool-cards" aria-label="What Jarvis did">
                    {message.tools.map((tool, index) => {
                      const { label, outcome } = describeTool(tool);
                      return (
                        <li key={`${index}:${tool}`} className={"tool-card " + outcome}>
                          <span aria-hidden="true">{outcome === "ok" ? "✓" : "✕"}</span>
                          {label}
                          <span className="sr-only">{outcome === "ok" ? " (done)" : " (didn't work or wasn't allowed)"}</span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            )}
          </div>
        ))}
        {waiting && (
          <div className={`bubble jarvis${draftReply ? "" : " thinking"}`}>
            {draftReply !== null && (
              <div className="text" aria-live="polite">{draftReply || (status?.pending ? "" : "Working…")}</div>
            )}
            {status?.pending ? (
              <>
                <div className="text">
                  Jarvis needs your approval: {status.pending.summary.split("\n")[0]}
                  {inCall ? " (say yes or no, or tap)" : ""}
                </div>
                <div className="row">
                  <button type="button" className="primary small-button" onClick={() => void decide(true)}>Allow</button>
                  <button type="button" className="small-button" onClick={() => void decide(false)}>Deny</button>
                </div>
              </>
            ) : draftReply === null && (
              <div className="text">Working…</div>
            )}
            {draftReply !== null && (
              <button
                type="button"
                className="small-button"
                disabled={stoppingReply}
                onClick={() => void stopReply()}
              >
                Stop
              </button>
            )}
            {steps.length > 0 && <div className="meta">{steps.map((_, i) => <span key={i}>step {i + 1}</span>)}</div>}
          </div>
        )}
        <div ref={end} />
      </div>

      <Visualizer inCall={inCall} status={callState} readLevel={readCallLevel.current} />
      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        <button
          type="button"
          className={recording ? "mic on" : "mic"}
          onClick={() => void toggleMic()}
          disabled={(waiting && !recording) || inCall}
          aria-pressed={recording}
          aria-label={recording ? "Stop and send" : "Talk to Jarvis"}
          title={recording ? "Stop and send" : "Talk to Jarvis"}
          style={recording ? { boxShadow: `0 0 0 ${2 + Math.round(level * 10)}px color-mix(in srgb, var(--danger) 35%, transparent)` } : undefined}
        >
          {recording ? "■" : "🎙"}
        </button>
        <textarea
          value={text}
          rows={1}
          placeholder={inCall ? `In a call · ${callState}` : recording ? "Listening… press ■ to send" : "Message Jarvis"}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void send();
            }
          }}
          disabled={recording}
        />
        <button type="submit" className="primary" disabled={!text.trim() || waiting || stoppingReply || recording}>
          Send
        </button>
        <button
          type="button"
          className={inCall ? "danger" : ""}
          onClick={() => void toggleCall()}
          disabled={recording || draftReply !== null}
          aria-pressed={inCall}
          title="Talk hands-free: every sentence goes to Jarvis and the reply is spoken"
        >
          {inCall ? "End call" : "Live call"}
        </button>
      </form>
    </div>
  );
}
