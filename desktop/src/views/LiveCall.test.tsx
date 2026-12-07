// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoomEvent } from "livekit-client";
import { ApiError, type JarvisClient } from "../api";
import type { LiveSession, LiveStatus } from "../liveApi";
import LiveCall from "./LiveCall";
import { BRAND } from "../branding";

const sdk = vi.hoisted(() => {
  const listeners = new Map<string, (...args: unknown[]) => void>();
  const local = { isLocal: true, audioLevel: 0.3, connectionQuality: "good", publishTrack: vi.fn() };
  const agent = { isLocal: false, isAgent: true, attributes: { "lk.agent.state": "listening" }, audioLevel: 0.8 };
  const room = {
    name: "desktop-room",
    on: (event: string, callback: (...args: unknown[]) => void) => listeners.set(event, callback),
    localParticipant: local,
    remoteParticipants: new Map([["agent", agent]]),
    activeSpeakers: [] as { isLocal: boolean; audioLevel: number }[],
    connect: vi.fn(),
    dispose: vi.fn(),
    switchActiveDevice: vi.fn(),
  };
  return { room, agent, listeners, capture: vi.fn() };
});

vi.mock("livekit-client", async importOriginal => ({
  ...await importOriginal<typeof import("livekit-client")>(),
  Room: class { constructor() { return sdk.room; } },
  createLocalAudioTrack: sdk.capture,
}));

class Mic {
  isMuted = false;
  mute = vi.fn(async () => { this.isMuted = true; });
  unmute = vi.fn(async () => { this.isMuted = false; });
  stop = vi.fn();
}

const mic = new Mic();
const session: LiveSession = { url: "wss://room.invalid", token: "test-only" };
const request = vi.fn<JarvisClient["request"]>();
const pendingPath = "/api/v1/live/pending?room=desktop-room";
let liveStatus: LiveStatus;

function open() {
  const view = render(<LiveCall client={{ request } as unknown as Pick<JarvisClient, "request">} />);
  fireEvent.click(screen.getByRole("button", { name: "Call" }));
  return view;
}

function emit(event: RoomEvent, ...args: unknown[]) {
  act(() => sdk.listeners.get(event)?.(...args));
}

beforeEach(() => {
  vi.resetAllMocks();
  sdk.listeners.clear();
  sdk.room.activeSpeakers = [];
  sdk.agent.attributes["lk.agent.state"] = "listening";
  sdk.room.connect.mockResolvedValue(undefined);
  sdk.room.dispose.mockResolvedValue(undefined);
  sdk.room.switchActiveDevice.mockResolvedValue(true);
  sdk.capture.mockResolvedValue(mic);
  liveStatus = { pending: null, busy: false, steps: [] };
  request.mockImplementation(async path => {
    if (path === pendingPath) return liveStatus;
    if (path === "/api/v1/approve") return { ok: true };
    return session;
  });
  mic.isMuted = false;
  document.documentElement.dataset.motion = "reduced";
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  delete document.documentElement.dataset.motion;
});

describe(`${BRAND.live}`, () => {
  it.each([
    ["Allow", true],
    ["Deny", false],
  ] as const)("%s answers a pending approval", async (label, allow) => {
    liveStatus.pending = { id: "approval-1", summary: "Open Calculator" };
    open();
    const button = await screen.findByRole("button", { name: label });
    expect(screen.getByRole("alert").textContent).toBe(`${BRAND.assistant} wants to: Open Calculator`);
    button.focus();
    fireEvent.keyDown(button, { key: "Escape" });
    expect(request).not.toHaveBeenCalledWith("/api/v1/approve", expect.anything());
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    expect(request).toHaveBeenCalledWith("/api/v1/approve", expect.objectContaining({
      method: "POST", body: JSON.stringify({ id: "approval-1", allow }),
    }));
    await waitFor(() => expect(screen.queryByRole("button", { name: label })).toBeNull());
    expect(screen.queryByText(`${BRAND.assistant} wants to: Open Calculator`)).toBeNull();
  });

  it("updates the steps while connected and stops polling on End call", async () => {
    vi.useFakeTimers();
    let connect!: () => void;
    sdk.room.connect.mockReturnValueOnce(new Promise<void>(resolve => { connect = resolve; }));
    const polls = () => request.mock.calls.filter(([path]) => path === pendingPath);
    open();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(polls()).toHaveLength(0);

    await act(async () => { connect(); });
    expect(polls()).toHaveLength(1);
    expect(request).toHaveBeenCalledWith(pendingPath, expect.objectContaining({ method: "GET" }));
    liveStatus = {
      pending: null, busy: true,
      steps: [{ tool: "file_search", summary: "Find the report" }, { tool: "file_read", summary: "Read the report" }],
    };
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(polls()).toHaveLength(2);
    expect(screen.getByText("Working...")).toBeTruthy();
    expect(screen.getByText("Find the report")).toBeTruthy();
    expect(screen.getByText("Read the report")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "End call" }));
    expect(polls()[1]?.[1]?.signal?.aborted).toBe(true);
    expect(screen.queryByText("Working...")).toBeNull();
    expect(screen.queryByText("Read the report")).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(polls()).toHaveLength(2);
  });

  it("requests a session, publishes the mic and follows the agent through a turn", async () => {
    open();
    expect(screen.getByText("Connecting")).toBeTruthy();
    await screen.findByText("Listening…");
    expect(request).toHaveBeenCalledWith("/api/v1/live/session", expect.objectContaining({ method: "POST" }));
    expect(sdk.room.connect).toHaveBeenCalledWith(session.url, session.token);
    expect(sdk.capture).toHaveBeenCalledWith({
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
    });
    expect(sdk.room.localParticipant.publishTrack).toHaveBeenCalledWith(mic, { source: "microphone" });
    expect(screen.queryByLabelText("Live captions")).toBeNull();
    sdk.agent.attributes["lk.agent.state"] = "thinking";
    emit(RoomEvent.ParticipantAttributesChanged, {}, sdk.agent);
    expect(screen.getByText("Thinking…")).toBeTruthy();
    roomSpeaking();
    expect(screen.getByText("Speaking…")).toBeTruthy();
    emit(RoomEvent.TranscriptionReceived, [{ id: "one", text: "Hel" }], sdk.agent);
    emit(RoomEvent.TranscriptionReceived, [{ id: "one", text: "Hello." }], sdk.agent);
    expect(screen.getByLabelText("Live captions").textContent).toBe("Hello.");
    emit(RoomEvent.Reconnecting);
    expect(screen.getByText("Connecting")).toBeTruthy();
    sdk.room.activeSpeakers = [];
    sdk.agent.attributes["lk.agent.state"] = "listening";
    emit(RoomEvent.Reconnected);
    expect(screen.getByText("Listening…")).toBeTruthy();
  });

  it("mutes and unmutes the published track and releases both sides on End call", async () => {
    open();
    await screen.findByText("Listening…");
    const audio = document.createElement("audio");
    const track = { kind: "audio", attach: () => audio, detach: vi.fn() };
    emit(RoomEvent.TrackSubscribed, track, {}, sdk.agent);
    expect(audio.isConnected).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Mute" }));
    fireEvent.click(await screen.findByRole("button", { name: "Unmute" }));
    await screen.findByRole("button", { name: "Mute" });
    expect(mic.mute).toHaveBeenCalledOnce();
    expect(mic.unmute).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "End call" }));
    expect(screen.getByText("Ended")).toBeTruthy();
    expect(mic.stop).toHaveBeenCalled();
    expect(track.detach).toHaveBeenCalledWith(audio);
    expect(audio.isConnected).toBe(false);
    expect(sdk.room.dispose).toHaveBeenCalledOnce();
    emit(RoomEvent.Reconnected);
    expect(screen.getByText("Ended")).toBeTruthy();
  });

  it.each([
    ["session", new ApiError(503, "disabled"), `${BRAND.live} is off`],
    ["capture", new DOMException("blocked", "NotAllowedError"), "Microphone access was denied."],
    ["connect", new Error("transport"), `Cannot connect to ${BRAND.live}.`],
  ] as const)("ends cleanly after a %s failure", async (stage, cause, expected) => {
    const step = stage === "session" ? request : stage === "capture" ? sdk.capture : sdk.room.connect;
    step.mockRejectedValueOnce(cause);
    open();
    expect((await screen.findByRole("alert")).textContent).toContain(expected);
    expect(screen.getByText("Ended")).toBeTruthy();
    expect(sdk.room.localParticipant.publishTrack).not.toHaveBeenCalled();
    expect(sdk.room.dispose).toHaveBeenCalledOnce();
  });

  it("drops a late session response after cancellation", async () => {
    let resolve!: (value: LiveSession) => void;
    request.mockReturnValueOnce(new Promise<LiveSession>(done => { resolve = done; }));
    open();
    fireEvent.click(screen.getByRole("button", { name: "End call" }));
    await act(async () => { resolve(session); });
    expect(sdk.room.connect).not.toHaveBeenCalled();
    expect(sdk.capture).not.toHaveBeenCalled();
  });

  it("releases a microphone granted after leaving the view", async () => {
    let resolve!: (value: Mic) => void;
    sdk.capture.mockReturnValueOnce(new Promise<Mic>(done => { resolve = done; }));
    const view = open();
    await waitFor(() => expect(sdk.capture).toHaveBeenCalledOnce());
    view.unmount();
    await act(async () => { resolve(mic); });
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(sdk.room.localParticipant.publishTrack).not.toHaveBeenCalled();
    expect(sdk.room.dispose).toHaveBeenCalledOnce();
  });
});

function roomSpeaking() {
  sdk.room.activeSpeakers = [sdk.agent];
  emit(RoomEvent.ActiveSpeakersChanged, sdk.room.activeSpeakers);
}
