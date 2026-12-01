import { useCallback, useEffect, useRef, useState } from "react";
import {
  ConnectionQuality, Room, RoomEvent, Track, createLocalAudioTrack,
  type LocalAudioTrack, type RemoteTrack,
} from "livekit-client";
import { ApiError, type JarvisClient } from "../api";
import { answerLiveApproval, requestLiveSession, requestLiveStatus, type LiveStatus } from "../liveApi";
import Visualizer, { type CallStatus } from "../ui/Visualizer";

type Phase = "Ready" | "Connecting" | "Listening" | "Thinking" | "Speaking" | "Ended";
type DeviceKind = "audioinput" | "audiooutput";
const statusText: Partial<Record<Phase, CallStatus>> = {
  Listening: "Listening…", Thinking: "Thinking…", Speaking: "Speaking…",
};
const capture = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
const approvalButtonStyle = { minHeight: "3rem", minWidth: "6rem" };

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
  if (error instanceof ApiError && error.status === 503) return "Jarvis Live is off";
  if (openingMic) {
    const name = error && typeof error === "object" && "name" in error ? error.name : "";
    if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
      return "Microphone access was denied. Check microphone access in Windows Settings.";
    }
    return "Cannot open the microphone. Check the selected input.";
  }
  return "Cannot connect to Jarvis Live.";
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
      setError("Cannot connect to Jarvis Live.");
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
    room.on(RoomEvent.TranscriptionReceived, segments => {
      if (live() && segments.length) setCaption(segments.map(segment => segment.text).join(" ").trim());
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
    room.on(RoomEvent.Disconnected, () => finish(call, "Cannot connect to Jarvis Live."));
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
  return (
    <section className="fill-height" aria-labelledby="live-title"
      style={{ display: "grid", gridTemplateRows: "auto 1fr auto", gap: "1rem" }}>
      <header className="topbar">
        <h1 id="live-title">Jarvis Live</h1>
        <label className="toggle">
          <input type="checkbox" checked={lowGpu} onChange={event => setLowGpu(event.target.checked)} />
          Low GPU mode
        </label>
      </header>
      <div style={{ display: "grid", alignContent: "center", justifyItems: "center", gap: "1rem" }}>
        {visual && !lowGpu ? <Visualizer inCall status={visual} readLevel={readLevel} /> : (
          <div role="status" style={{ display: "grid", justifyItems: "center", gap: "0.5rem" }}>
            <span aria-hidden="true" style={{ border: "2px solid var(--accent)", borderRadius: "50%", width: 48, height: 48 }} />
            {visual ?? phase}
          </div>
        )}
        {(active || phase === "Ended") && <span aria-label="Call duration">{duration}</span>}
        {active && <div style={{ width: "min(100%, 32rem)", overflowWrap: "anywhere" }}>
          <div className="muted" style={{ textAlign: "center" }}>Connection quality · {quality}</div>
          <div role="status" aria-atomic="false">
            {connected && liveStatus?.busy && <>
              <p>Working...</p>
              {liveStatus.steps.length > 0 && <ul className="muted">
                {liveStatus.steps.map(({ tool, summary }, index) => (
                  <li key={`${index}:${tool}`}>{summary}</li>
                ))}
              </ul>}
            </>}
          </div>
          <div style={approval ? {
            marginTop: "1rem", padding: "1rem", border: "1px solid var(--accent)", borderRadius: "0.75rem",
          } : undefined}>
            {/* Rendered only while an approval waits: an alert is announced when it appears, and an empty one
                would hide the call's error message from screen readers and tests. */}
            {approval && <p id="live-approval" role="alert" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
              {`Jarvis wants to: ${approval.summary}`}
            </p>}
            {approval && <div className="row" role="group" aria-labelledby="live-approval"
              style={{ flexWrap: "wrap", marginTop: "0.75rem" }}>
              <button type="button" className="primary" disabled={answering} style={approvalButtonStyle}
                onClick={() => void answerApproval(true)}>Allow</button>
              <button type="button" className="danger" disabled={answering} style={approvalButtonStyle}
                onClick={() => void answerApproval(false)}>Deny</button>
            </div>}
          </div>
        </div>}
        {caption && <p aria-label="Live captions" aria-live="polite">{caption}</p>}
        {error && <p role="alert">{error}</p>}
        <div ref={playback} hidden />
        {blockedAudio && <button onClick={() => {
          const call = current.current;
          void call?.room.startAudio().catch(() => {
            if (current.current === call) setError("Cannot play call audio.");
          });
        }}>Enable sound</button>}
      </div>
      <footer style={{ display: "grid", gap: "1rem", paddingBottom: "1rem" }}>
        <div className="row" style={{ flexWrap: "wrap" }}>
          {(["audioinput", "audiooutput"] as const).map(kind => {
            const label = kind === "audioinput" ? "Microphone" : "Speaker";
            return (
              <label key={kind}>{label}{" "}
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
        <div className="row">
          {active ? <>
            <button disabled={phase === "Connecting" || busy} aria-pressed={muted} onClick={() => void toggleMute()}>
              {muted ? "Unmute" : "Mute"}
            </button>
            <button className="danger" onClick={() => { if (current.current) finish(current.current); }}>End call</button>
          </> : <button className="primary" onClick={() => void start()}>Call</button>}
        </div>
      </footer>
    </section>
  );
}
