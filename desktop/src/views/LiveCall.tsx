import "./LiveCall.css";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ConnectionQuality, Room, RoomEvent, Track, createLocalAudioTrack,
  type LocalAudioTrack, type RemoteTrack,
} from "livekit-client";
import { ApiError, type JarvisClient } from "../api";
import { answerLiveApproval, requestLiveSession, requestLiveStatus, type LiveStatus } from "../liveApi";
import Visualizer, { type CallStatus } from "../ui/Visualizer";
import { BRAND } from "../branding";

type Phase = "Ready" | "Connecting" | "Listening" | "Thinking" | "Speaking" | "Ended";
type DeviceKind = "audioinput" | "audiooutput";
const statusText: Partial<Record<Phase, CallStatus>> = {
  Listening: "Listening…", Thinking: "Thinking…", Speaking: "Speaking…",
};
const capture = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };

const iconPaths = {
  voice: "M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4",
  captions: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM6 10h4m3 0h5M6 14h7m3 0h2",
  steps: "m3 7 1.5 1.5L7 5.5M10 7h11M3 13l1.5 1.5L7 11.5M10 13h11M10 19h11",
  shield: "m12 3 8 3v5c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6l8-3Zm0 5v5m0 3h.01",
  check: "m4 12 5 5L20 6",
  mic: "M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0V6ZM5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6",
  micOff: "m3 3 18 18M9 9v3a3 3 0 0 0 5 2m1-4V6a3 3 0 0 0-5.5-1.6M5 11v1a7 7 0 0 0 11.9 5m2-4a7 7 0 0 0 .1-1v-1m-7 8v3m-3 0h6",
  speaker: "M3 9h4l5-4v14l-5-4H3V9Zm13-1a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14",
  call: "m6 3 3 1 1 4-2 2a15 15 0 0 0 6 6l2-2 4 1 1 3c0 2-1.5 3-3.5 3C10 20 4 14 3 6.5 3 4.5 4 3 6 3Z",
  end: "M3 12c4-5 14-5 18 0l.5 3a1 1 0 0 1-1 1.2H17a1 1 0 0 1-1-1v-2a14 14 0 0 0-8 0v2a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1.2l.5-3Z",
};

function Icon({ name }: { name: keyof typeof iconPaths }) {
  return (
    <svg className="lc-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false">
      <path d={iconPaths[name]} />
    </svg>
  );
}

interface Call {
  room: Room;
  request: AbortController;
  mic?: LocalAudioTrack;
  audio: Map<RemoteTrack, HTMLMediaElement>;
  started?: number;
  timer?: number;
  answering?: boolean;
}

function detach(call: Call, track: RemoteTrack) {
  const element = call.audio.get(track);
  if (element) {
    track.detach(element);
    element.remove();
    call.audio.delete(track);
  }
}

function release(call: Call) {
  call.request.abort();
  window.clearInterval(call.timer);
  call.mic?.stop();
  for (const track of call.audio.keys()) detach(call, track);
  void call.room.dispose().catch(() => undefined);
}

function failure(error: unknown, openingMic: boolean) {
  if (error instanceof ApiError && error.status === 503) return `${BRAND.live} is off`;
  if (openingMic) {
    const name = error && typeof error === "object" && "name" in error ? error.name : "";
    if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
      return "Microphone access was denied. Check microphone access in Windows Settings.";
    }
    return "Cannot open the microphone. Check the selected input.";
  }
  return `Cannot connect to ${BRAND.live}.`;
}

function useDevices(micOpen: boolean) {
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!media?.enumerateDevices) return;
    let revision = 0;
    const refresh = async () => {
      const current = ++revision;
      try {
        const items = await media.enumerateDevices();
        if (current === revision) setDevices(items);
      } catch {
        if (current === revision) setDevices([]);
      }
    };
    void refresh();
    media.addEventListener?.("devicechange", refresh);
    return () => {
      ++revision;
      media.removeEventListener?.("devicechange", refresh);
    };
  }, [micOpen]);
  return devices;
}

export default function LiveCall({ client }: { client: Pick<JarvisClient, "request"> }) {
  const current = useRef<Call | null>(null);
  const playback = useRef<HTMLDivElement>(null);
  const [phase, setPhase] = useState<Phase>("Ready");
  const [seconds, setSeconds] = useState(0);
  const [quality, setQuality] = useState(ConnectionQuality.Unknown);
  const [caption, setCaption] = useState("");
  const [captionSpeaker, setCaptionSpeaker] = useState("");
  const [error, setError] = useState("");
  const [muted, setMuted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [blockedAudio, setBlockedAudio] = useState(false);
  const [lowGpu, setLowGpu] = useState(false);
  const [input, setInput] = useState("default");
  const [output, setOutput] = useState("default");
  const [liveStatus, setLiveStatus] = useState<LiveStatus | null>(null);
  const [answeredId, setAnsweredId] = useState<string | null>(null);
  const [answering, setAnswering] = useState(false);
  const active = phase !== "Ready" && phase !== "Ended";
  const connected = active && phase !== "Connecting";
  const devices = useDevices(connected);
  const pending = liveStatus?.pending;
  const approval = connected && pending && pending.id !== answeredId ? pending : null;

  useEffect(() => () => {
    const call = current.current;
    current.current = null;
    if (call) release(call);
  }, []);

  function finish(call: Call, message = "") {
    if (current.current !== call) return;
    current.current = null;
    release(call);
    if (call.started !== undefined) setSeconds(Math.floor((performance.now() - call.started) / 1000));
    setPhase("Ended");
    setCaption("");
    setBusy(false);
    setBlockedAudio(false);
    setLiveStatus(null);
    setAnsweredId(null);
    setAnswering(false);
    setError(message);
  }

  const readLevel = useCallback((source: "mic" | "playback") => {
    const call = current.current;
    if (!call) return 0;
    if (source === "mic") return call.mic?.isMuted ? 0 : call.room.localParticipant.audioLevel;
    return call.room.activeSpeakers.find(peer => !peer.isLocal)?.audioLevel ?? 0;
  }, []);

  async function start() {
    if (current.current) return;
    setError("");
    setCaption("");
    setMuted(false);
    setSeconds(0);
    setQuality(ConnectionQuality.Unknown);
    setPhase("Connecting");
    let call: Call;
    try {
      const room = new Room(output === "default" ? {} : { audioOutput: { deviceId: output } });
      call = { room, request: new AbortController(), audio: new Map() };
    } catch {
      setPhase("Ended");
      setError(`Cannot connect to ${BRAND.live}.`);
      return;
    }
    current.current = call;
    const { room } = call;
    const live = () => current.current === call;
    let reconnecting = false;
    let lastSpeakerWasLocal = false;
    const sync = () => {
      if (!live() || call.started === undefined || reconnecting) return;
      const agent = Array.from(room.remoteParticipants.values()).find(peer => peer.isAgent)
        ?? room.remoteParticipants.values().next().value;
      const state = agent?.attributes["lk.agent.state"];
      const speaking = room.activeSpeakers.some(peer => !peer.isLocal);
      const listening = room.activeSpeakers.includes(room.localParticipant);
      if (speaking || state === "speaking") lastSpeakerWasLocal = false;
      else if (listening) lastSpeakerWasLocal = true;
      if (speaking || state === "speaking") setPhase("Speaking");
      else if (listening) setPhase("Listening");
      else if (state === "thinking" || (!state && lastSpeakerWasLocal)) setPhase("Thinking");
      else setPhase("Listening");
    };

    let polling = false;
    async function pollLiveStatus() {
      if (!live() || reconnecting || polling) return;
      polling = true;
      try {
        const status = await requestLiveStatus(client, room.name, call.request.signal);
        if (live() && !reconnecting) setLiveStatus(status);
      } catch {
        // The next poll retries.
      } finally {
        polling = false;
      }
    }

    room.on(RoomEvent.TrackSubscribed, (track) => {
      if (!live() || track.kind !== Track.Kind.Audio || call.audio.has(track) || !playback.current) return;
      const element = track.attach();
      call.audio.set(track, element);
      playback.current.appendChild(element);
    });
    room.on(RoomEvent.TrackUnsubscribed, track => detach(call, track));
    room.on(RoomEvent.AudioPlaybackStatusChanged, () => {
      if (live()) setBlockedAudio(!room.canPlaybackAudio);
    });
    room.on(RoomEvent.ActiveSpeakersChanged, sync);
    room.on(RoomEvent.ParticipantAttributesChanged, sync);
    room.on(RoomEvent.ParticipantConnected, sync);
    room.on(RoomEvent.TranscriptionReceived, (segments, participant) => {
      if (!live() || !segments.length) return;
      setCaptionSpeaker(participant?.isLocal ? "You" : participant?.isAgent ? BRAND.assistant : "");
      setCaption(segments.map(segment => segment.text).join(" ").trim());
    });
    room.on(RoomEvent.ConnectionQualityChanged, (next, peer) => {
      if (live() && peer.isLocal) setQuality(next);
    });
    const reconnect = () => {
      reconnecting = true;
      if (!live()) return;
      setLiveStatus(null);
      setPhase("Connecting");
    };
    room.on(RoomEvent.Reconnecting, reconnect);
    room.on(RoomEvent.SignalReconnecting, reconnect);
    room.on(RoomEvent.Reconnected, () => {
      reconnecting = false;
      sync();
    });
    room.on(RoomEvent.Disconnected, () => finish(call, `Cannot connect to ${BRAND.live}.`));
    room.on(RoomEvent.ParticipantDisconnected, () => {
      if (live() && !room.remoteParticipants.size) finish(call);
    });

    let openingMic = false;
    try {
      const session = await requestLiveSession(client, call.request.signal);
      if (!live()) return;
      await room.connect(session.url, session.token);
      if (!live()) return;
      openingMic = true;
      const mic = await createLocalAudioTrack({
        ...capture, ...(input === "default" ? {} : { deviceId: { exact: input } }),
      });
      if (!live()) {
        mic.stop();
        return;
      }
      openingMic = false;
      call.mic = mic;
      await room.localParticipant.publishTrack(mic, { source: Track.Source.Microphone });
      if (!live()) return;
      const started = performance.now();
      call.started = started;
      call.timer = window.setInterval(() => {
        setSeconds(Math.floor((performance.now() - started) / 1000));
        void pollLiveStatus();
      }, 1000);
      void pollLiveStatus();
      setQuality(room.localParticipant.connectionQuality);
      sync();
    } catch (cause) {
      finish(call, failure(cause, openingMic));
    }
  }

  async function answerApproval(allow: boolean) {
    const call = current.current;
    if (!call || !approval || call.answering) return;
    call.answering = true;
    setAnswering(true);
    setError("");
    try {
      await answerLiveApproval(client, approval.id, allow, call.request.signal);
      if (current.current === call) setAnsweredId(approval.id);
    } catch {
      if (current.current === call) setError("Cannot send your answer. Try again.");
    } finally {
      if (current.current === call) {
        call.answering = false;
        setAnswering(false);
      }
    }
  }

  async function toggleMute() {
    const call = current.current;
    const mic = call?.mic;
    if (!call || !mic || busy) return;
    setBusy(true);
    setError("");
    try {
      if (mic.isMuted) await mic.unmute();
      else await mic.mute();
      if (current.current === call) setMuted(mic.isMuted);
    } catch {
      if (current.current === call) setError("Cannot change microphone mute.");
    } finally {
      if (current.current === call) setBusy(false);
    }
  }

  async function selectDevice(kind: DeviceKind, id: string) {
    const call = current.current;
    const select = kind === "audioinput" ? setInput : setOutput;
    if (!call) return select(id);
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const switched = await call.room.switchActiveDevice(kind, id);
      if (!switched) throw new Error();
      if (current.current === call) select(id);
    } catch {
      if (current.current === call) setError("Cannot switch to that audio device.");
    } finally {
      if (current.current === call) setBusy(false);
    }
  }

  const duration = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  const visual = statusText[phase];
  const working = connected && liveStatus?.busy;
  return (
    <section className="lc-view" aria-labelledby="live-title">
      <header className="lc-panel lc-header">
        <div className="lc-heading">
          <Icon name="voice" />
          <h1 id="live-title">{BRAND.live}</h1>
        </div>
        {(active || phase === "Ended") && (
          <div className="lc-session">
            {connected && <span className="lc-connected">In call</span>}
            <span className="lc-duration" aria-label="Call duration">{duration}</span>
          </div>
        )}
        <label className="lc-gpu toggle">
          <input type="checkbox" checked={lowGpu} onChange={event => setLowGpu(event.target.checked)} />
          Low GPU mode
        </label>
      </header>

      <div className="lc-workspace">
        <div className="lc-left">
          <section className="lc-panel lc-stage" aria-label="Voice call">
            <div className="lc-stage-center">
              {visual && !lowGpu ? (
                <Visualizer inCall status={visual} readLevel={readLevel} />
              ) : (
                <div className="lc-static" role="status">
                  <div className="lc-orbit" aria-hidden="true">
                    <div className="lc-core" />
                  </div>
                  <span className="lc-phase"><Icon name="voice" />{visual ?? phase}</span>
                </div>
              )}
            </div>
            {active && (
              <div className="lc-quality">Connection quality · {quality}</div>
            )}
          </section>

          {active && (
            <div className="lc-task-status" role="status" aria-atomic="false">
              {working && liveStatus && (
                <section className="lc-panel lc-task">
                  <div className="lc-task-head">
                    <h2 className="lc-section-label"><Icon name="steps" />Task steps</h2>
                    <p className="lc-working">Working...</p>
                  </div>
                  {liveStatus.steps.length > 0 && (
                    <ul className="lc-steps">
                      {liveStatus.steps.map(({ tool, summary }, index) => (
                        <li key={`${index}:${tool}`}>
                          <span className="lc-step-number">Step {index + 1}</span>
                          <span>{summary}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              )}
            </div>
          )}

          {approval && (
            <section className="lc-approval">
              <h2 className="lc-section-label"><Icon name="shield" />Needs your OK</h2>
              <p id="live-approval" role="alert">{`${BRAND.assistant} wants to: ${approval.summary}`}</p>
              <div className="lc-approval-actions" role="group" aria-labelledby="live-approval">
                <button type="button" className="lc-button lc-primary" disabled={answering}
                  onClick={() => void answerApproval(true)}><Icon name="check" />Allow</button>
                <button type="button" className="lc-button" disabled={answering}
                  onClick={() => void answerApproval(false)}>Deny</button>
              </div>
            </section>
          )}
        </div>

        <section className="lc-panel lc-transcript" aria-labelledby="lc-transcript-title">
          <h2 className="lc-transcript-title" id="lc-transcript-title">
            <Icon name="captions" />Live transcript
          </h2>
          <div className="lc-feed">
            {caption ? (
              <div className="lc-turn" data-local={captionSpeaker === "You"}>
                {captionSpeaker && <span className="lc-speaker">{captionSpeaker}</span>}
                <p className="lc-caption" aria-label="Live captions" aria-live="polite">{caption}</p>
              </div>
            ) : (
              <p className="lc-empty">Captions appear here during a call.</p>
            )}
          </div>
        </section>
      </div>

      <div ref={playback} hidden />
      {error && <p className="lc-error" role="alert">{error}</p>}

      <footer className="lc-panel lc-dock">
        <div className="lc-devices">
          {(["audioinput", "audiooutput"] as const).map(kind => {
            const label = kind === "audioinput" ? "Microphone" : "Speaker";
            return (
              <label className="lc-device" key={kind}>
                <span className="lc-device-label">
                  <Icon name={kind === "audioinput" ? "mic" : "speaker"} />{label}
                </span>
                <select value={kind === "audioinput" ? input : output} disabled={busy || phase === "Connecting"}
                  onChange={event => void selectDevice(kind, event.target.value)}>
                  <option value="default">System default</option>
                  {devices.filter(d => d.kind === kind && d.deviceId && d.deviceId !== "default").map((d, i) =>
                    <option key={d.deviceId} value={d.deviceId}>{d.label || label + " " + (i + 1)}</option>)}
                </select>
              </label>
            );
          })}
        </div>
        <div className="lc-controls">
          {blockedAudio && <button className="lc-button" onClick={() => {
            const call = current.current;
            void call?.room.startAudio().catch(() => {
              if (current.current === call) setError("Cannot play call audio.");
            });
          }}><Icon name="speaker" />Enable sound</button>}
          {active ? <>
            <button className="lc-button lc-mute" disabled={phase === "Connecting" || busy}
              aria-pressed={muted} onClick={() => void toggleMute()}>
              <Icon name={muted ? "micOff" : "mic"} />{muted ? "Unmute" : "Mute"}
            </button>
            <button className="lc-button lc-end" onClick={() => { if (current.current) finish(current.current); }}>
              <Icon name="end" />End call
            </button>
          </> : (
            <button className="lc-button lc-primary" onClick={() => void start()}>
              <Icon name="call" />Call
            </button>
          )}
        </div>
      </footer>
    </section>
  );
}
