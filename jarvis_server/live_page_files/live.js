const statusLine = document.getElementById("phase");
const duration = document.getElementById("duration");
const errorLine = document.getElementById("error");
const startButton = document.getElementById("start");
const muteButton = document.getElementById("mute");
const muteLabel = document.getElementById("mute-label");
const endButton = document.getElementById("end");
const soundButton = document.getElementById("sound");
const routeButton = document.getElementById("route");
const routeLabel = document.getElementById("route-label");
const audioDevice = document.getElementById("audio-device");
const caption = document.getElementById("caption");
const lastLine = document.getElementById("last-line");
const approval = document.getElementById("approval");
const approvalSummary = document.getElementById("approval-summary");
const allowButton = document.getElementById("allow");
const denyButton = document.getElementById("deny");
const working = document.getElementById("working");
const stepList = document.getElementById("steps");
let waiting = null;  // the approval shown now: {id, summary}

// An action Jarvis wants to do on the PC waits for a tap here (the same rule as the rest of the phone app).
async function checkApproval(call) {
  if (active !== call || call.polling) return;
  call.polling = true;
  try {
    const url = "/api/v1/live/pending?room=" + encodeURIComponent(call.room.name);
    const response = await fetch(url, { credentials: "same-origin", cache: "no-store", signal: call.request.signal });
    if (!response.ok || active !== call) return;
    const { pending, busy, steps } = await response.json();
    if (active !== call) return;
    working.hidden = !busy;
    const lines = busy && Array.isArray(steps) ? steps.map(s => `${s.tool} · ${s.summary}`).join("\n") : "";
    if (stepList.textContent !== lines) stepList.textContent = lines;
    showApproval(pending && typeof pending.id === "string" ? pending : null);
  } catch {
    // the next check tries again
  } finally {
    call.polling = false;
  }
}

function showApproval(pending) {
  if ((pending && pending.id) === (waiting && waiting.id)) return;
  waiting = pending;
  approval.hidden = !pending;
  allowButton.disabled = denyButton.disabled = false;
  approvalSummary.textContent = pending ? String(pending.summary || "").slice(0, 600) : "";
  if (pending) navigator.vibrate?.(200);
}

async function answerApproval(allow) {
  const shown = waiting;
  if (!shown) return;
  allowButton.disabled = denyButton.disabled = true;
  try {
    await fetch("/approve", {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: shown.id, allow }),
    });
  } catch {
    errorLine.textContent = "Couldn't send your answer. Try again.";
    allowButton.disabled = denyButton.disabled = false;
    return;
  }
  if (waiting === shown) showApproval(null);
}

// Inside the Jarvis app the call sounds like a phone call: earpiece first (screen off at your ear), Speaker on request.
const app = window.JarvisApp && typeof window.JarvisApp.callAudio === "function" ? window.JarvisApp : null;
let onSpeaker = false;

function route(target) {
  if (!app) return;
  try {
    app.callAudio(target);
  } catch {
    // an older app without call audio: the WebView's default output
  }
}

// Which device the call uses ("headset:<name>", "earpiece", "speaker"), from the app; a Bluetooth headset's
// microphone and speaker carry the call when one is connected.
let headset = "";

function device() {
  try {
    return app && typeof app.callAudioDevice === "function" ? String(app.callAudioDevice() || "") : "";
  } catch {
    return "";
  }
}

function showRoute() {
  const now = device();
  if (!onSpeaker) headset = now.startsWith("headset:") ? now.slice(8) || "Headset" : "";
  routeLabel.textContent = onSpeaker ? (headset ? "Headset" : "Earpiece") : "Speaker";
  routeButton.setAttribute("aria-pressed", String(onSpeaker));
  audioDevice.textContent = !onSpeaker && headset ? "Using " + headset : "";
  audioDevice.hidden = !audioDevice.textContent;
}

function showMute(muted) {
  muteLabel.textContent = muted ? "Unmute" : "Mute";
  muteButton.dataset.muted = String(muted);
}

const playback = document.getElementById("playback");
const cantConnect = "Can't connect to Jarvis Live.";
let active = null;

function showPhase(value) {
  if (statusLine.textContent !== value) statusLine.textContent = value;
  statusLine.dataset.phase = value;
}

function tick(call) {
  const seconds = Math.floor((performance.now() - call.started) / 1000);
  duration.textContent = Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  if (app && seconds % 2 === 0) showRoute();  // a headset connected or dropped mid-call
}

function detach(call, track) {
  const element = call.audio.get(track);
  if (!element) return;
  track.detach(element);
  element.remove();
  call.audio.delete(track);
}

function finish(call, message = "") {
  if (!call || active !== call) return;
  active = null;
  call.request.abort();
  clearInterval(call.timer);
  if (call.started !== undefined) tick(call);
  call.mic?.stop();
  if (call.ownsMic) window.JarvisApp?.micInUse(false);
  for (const track of call.audio.keys()) detach(call, track);
  void call.room.dispose().catch(() => {});
  muteButton.hidden = true;
  endButton.hidden = true;
  soundButton.hidden = true;
  routeButton.hidden = true;
  route("off");
  headset = "";
  audioDevice.hidden = true;
  clearInterval(call.approvals);
  showApproval(null);
  working.hidden = true;
  stepList.textContent = "";
  caption.hidden = true;
  lastLine.textContent = "";
  startButton.hidden = false;
  showPhase("Ended");
  errorLine.textContent = message;
}

function bindRoom(call, events) {
  const { room } = call;
  let lastLocal = false;
  const update = () => {
    if (active !== call || call.started === undefined || call.reconnecting) return;
    // A private Live room has two participants: the phone and the dispatched agent.
    const agent = room.remoteParticipants.values().next().value;
    const state = agent?.attributes?.["lk.agent.state"];
    const remote = room.activeSpeakers.some(peer => !peer.isLocal);
    const local = !call.mic.isMuted && room.activeSpeakers.includes(room.localParticipant);
    if (remote || state === "speaking") {
      lastLocal = false;
      showPhase("Speaking");
    } else if (local) {
      lastLocal = true;
      showPhase("Listening");
    } else {
      showPhase(state === "thinking" || (!state && lastLocal) ? "Thinking" : "Listening");
    }
  };
  room.on(events.ActiveSpeakersChanged, update);
  room.on(events.ParticipantAttributesChanged, update);
  room.on(events.ParticipantConnected, update);
  if (events.TranscriptionReceived) {
    room.on(events.TranscriptionReceived, (segments, participant) => {
      if (active !== call || !participant || participant !== room.remoteParticipants.get(participant.identity)) return;
      for (const segment of segments) {
        if (segment.final && typeof segment.text === "string" && segment.text.trim()) {
          lastLine.textContent = segment.text.trim();
          caption.hidden = false;
        }
      }
    });
  }
  room.on(events.TrackSubscribed, track => {
    if (active !== call || track.kind !== "audio" || call.audio.has(track)) return;
    const element = track.attach();
    call.audio.set(track, element);
    playback.appendChild(element);
  });
  room.on(events.TrackUnsubscribed, track => detach(call, track));
  room.on(events.AudioPlaybackStatusChanged, () => {
    if (active === call) soundButton.hidden = room.canPlaybackAudio;
  });
  const reconnect = () => {
    if (active !== call) return;
    call.reconnecting = true;
    showPhase("Connecting");
  };
  room.on(events.Reconnecting, reconnect);
  room.on(events.SignalReconnecting, reconnect);
  room.on(events.Reconnected, () => {
    call.reconnecting = false;
    update();
  });
  room.on(events.Disconnected, () => finish(call, cantConnect));
  room.on(events.ParticipantDisconnected, () => finish(call));
  return update;
}

async function start() {
  if (active) return;
  errorLine.textContent = "";
  duration.textContent = "0:00";
  let call;
  let openingMic = false;
  try {
    const sdk = window.LivekitClient;
    call = { room: new sdk.Room(), request: new AbortController(), audio: new Map() };
    active = call;
    const update = bindRoom(call, sdk.RoomEvent);
    showPhase("Connecting");
    startButton.hidden = true;
    endButton.hidden = false;
    const response = await fetch("/api/v1/live/session", {
      method: "POST", credentials: "same-origin", mode: "same-origin", redirect: "error",
      cache: "no-store", signal: call.request.signal,
    });
    if (active !== call) return;
    if (response.status === 503) return finish(call, "Jarvis Live is off");
    if (response.status === 403) return finish(call, "Allow Jarvis Live calls from this phone in Jarvis Desktop");
    if (!response.ok) throw new Error();
    const { url, token } = await response.json();
    if (active !== call) return;
    if (typeof url !== "string" || !/^wss?:\/\//.test(url) || typeof token !== "string" || !token) {
      throw new Error();
    }
    await call.room.connect(url, token);
    if (active !== call) return;
    openingMic = true;
    call.ownsMic = true;
    window.JarvisApp?.micInUse(true);
    const mic = await sdk.createLocalAudioTrack({
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
    });
    if (active !== call) {
      mic.stop();
      return;
    }
    openingMic = false;
    call.mic = mic;
    await call.room.localParticipant.publishTrack(mic, { source: sdk.Track.Source.Microphone });
    if (active !== call) return;
    call.started = performance.now();
    call.timer = setInterval(() => tick(call), 1000);
    call.approvals = setInterval(() => checkApproval(call), 1000);
    muteButton.disabled = false;
    muteButton.hidden = false;
    showMute(false);
    soundButton.hidden = call.room.canPlaybackAudio;
    if (app) {
      // After the microphone is open: the WebView sets up its own call audio when it starts the microphone.
      route(onSpeaker ? "speaker" : "earpiece");
      showRoute();
      routeButton.hidden = false;
    }
    update();
  } catch (error) {
    if (!call) {
      showPhase("Ended");
      errorLine.textContent = cantConnect;
      return;
    }
    const denied = ["NotAllowedError", "PermissionDeniedError", "SecurityError"].includes(error?.name);
    const micError = denied ? "Microphone access denied. Allow it in Android Settings." : "Can't open the microphone.";
    finish(call, openingMic ? micError : cantConnect);
  }
}

startButton.addEventListener("click", start);
allowButton.addEventListener("click", () => answerApproval(true));
denyButton.addEventListener("click", () => answerApproval(false));
routeButton.addEventListener("click", () => {
  if (!active) return;
  onSpeaker = !onSpeaker;
  route(onSpeaker ? "speaker" : "earpiece");
  showRoute();
});
endButton.addEventListener("click", () => finish(active));
muteButton.addEventListener("click", async () => {
  const call = active;
  if (!call?.mic || muteButton.disabled) return;
  muteButton.disabled = true;
  errorLine.textContent = "";
  try {
    if (call.mic.isMuted) await call.mic.unmute();
    else await call.mic.mute();
    if (active === call) showMute(call.mic.isMuted);
  } catch {
    if (active === call) errorLine.textContent = "Can't change microphone mute.";
  } finally {
    if (active === call) muteButton.disabled = false;
  }
});
soundButton.addEventListener("click", async () => {
  const call = active;
  if (!call) return;
  try {
    await call.room.startAudio();
    if (active === call) soundButton.hidden = call.room.canPlaybackAudio;
  } catch {
    if (active === call) errorLine.textContent = "Can't play call audio.";
  }
});
window.addEventListener("pagehide", () => finish(active));
document.addEventListener("visibilitychange", () => {
  if (document.hidden) finish(active);
});
