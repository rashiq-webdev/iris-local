// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";
import { LIVE_STEP_DONE, MODEL_STEP_DONE, type SetupStatus } from "../onboardingApi";
import SetupWizard from "./SetupWizard";
import { classify } from "./setup/PrepareStep";
import { verdict } from "./setup/Steps";
import { HUB } from "./aiHubFixture";
import { fake, freshStatus, idle, running, type Fake } from "./setupFixture";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn(async () => true) }));
vi.mock("./LiveSetup", () => ({ default: () => <div>live setup stand-in</div> }));

const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });
const click = async (name: string | RegExp) => { fireEvent.click(screen.getByRole("button", { name })); await flush(); };
const heading = (name: string | RegExp) => screen.getByRole("heading", { name });
const steps = (f: Fake) => f.posts.filter(p => p.body.op === "step").map(p => `${p.body.id}:${p.body.state}`);
const noMic = vi.fn(async () => { throw new Error("blocked"); });

function mount(f: Fake, onFinish = vi.fn(), initial: SetupStatus | null = f.state) {
  render(<SetupWizard client={f.client} initial={initial} onFinish={onFinish} openMeter={noMic} />);
  return onFinish;
}

beforeEach(() => { window.localStorage.clear(); Element.prototype.scrollIntoView = () => undefined; });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.mocked(confirmAsk).mockClear(); });

describe("Iris Setup", () => {
  it("names itself with the brand constants and starts at Welcome with the standard level", async () => {
    mount(fake());
    expect(heading(`Welcome to ${BRAND.assistant}`)).toBeTruthy();
    expect(screen.getByText(BRAND.setup)).toBeTruthy();
    expect((screen.getByRole("radio", { name: /Standard/ }) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText(/Step 1 of 10: Welcome/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Hey Jarvis/);
  });

  it("the level is saved on the server and is not the permission mode", async () => {
    const f = fake();
    mount(f);
    fireEvent.click(screen.getByRole("radio", { name: /Easy/ }));
    await flush();
    expect(f.state.level).toBe("easy");
    expect(f.posts.every(p => p.path === "/api/v1/setup/update")).toBe(true);  // no settings or permission route is touched
    expect(screen.getByText(/does not change what .* is allowed to do/)).toBeTruthy();
  });

  it("walks all ten steps, saving each one, and ends with 'complete'", async () => {
    const f = fake({ hub: { download: { ...idle } } });
    f.hub.models.find(m => m.id === "qwen3.5-9b")!.installed = true;
    const onFinish = mount(f);
    await click("Start");
    await click("Continue");                                    // intent: nothing picked
    await click("Continue");                                    // check
    expect(heading("Choose your AI model")).toBeTruthy();
    await click("Use installed model");                         // the 9B that is already here
    expect(heading("Voice and microphone")).toBeTruthy();
    await click("Skip for now");
    expect(heading("Connect your phone")).toBeTruthy();
    await click("Skip for now");
    await click("I understand");
    expect(heading(`Say hello to ${BRAND.assistant}`)).toBeTruthy();
    await click("Send");
    expect(f.chat).toHaveBeenCalledWith("What can you help me with on this PC?");
    expect(screen.getByText(/I can open apps/)).toBeTruthy();
    expect(screen.getByText(/Answered by Qwen3.5 9B/)).toBeTruthy();
    await click("Continue");
    expect(heading(`${BRAND.assistant} is ready`)).toBeTruthy();
    expect(screen.getByText(/Skipped: Voice, Your phone/)).toBeTruthy();
    await click(`Start using ${BRAND.assistant}`);
    expect(onFinish).toHaveBeenCalledWith(undefined);
    expect(f.state.completed).toBe(true);
    expect(steps(f)).toEqual(expect.arrayContaining(["welcome:done", "intent:done", "check:done", "model:done", "prepare:done", "voice:skipped", "phone:skipped", "privacy:done", "chat:done", "ready:done"]));
    // the old flags are written at the end, so an older build agrees
    expect(window.localStorage.getItem(MODEL_STEP_DONE)).toBe("done");
    expect(window.localStorage.getItem(LIVE_STEP_DONE)).toBe("done");
  });

  it("resumes at the first pending step", () => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done" }, resume_at: "model" } });
    mount(f);
    expect(heading("Choose your AI model")).toBeTruthy();
    expect(screen.getByText(/Step 4 of 10/)).toBeTruthy();
  });

  it("skips voice and phone for someone who asked only for other things, and offers them to someone who asked", async () => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done" }, resume_at: "intent" } });
    mount(f);
    fireEvent.click(screen.getByRole("checkbox", { name: /Chat and questions/ }));
    await click("Continue");
    expect(f.state.intents).toEqual(["chat"]);
    await click("Continue");   // check
    await click("Skip for now");  // model: Reflex only
    expect(heading("Your privacy, in plain words")).toBeTruthy();   // voice, phone auto-skipped
    expect(steps(f)).toEqual(expect.arrayContaining(["voice:skipped", "phone:skipped"]));
    cleanup();
    const g = fake({ status: { intents: ["voice"], steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done", model: "done", prepare: "done" }, resume_at: "voice" } });
    mount(g);
    expect(screen.getByText(/You asked for voice/)).toBeTruthy();
  });

  it("a failed save never blocks the person and says so", async () => {
    const f = fake();
    f.failSetup = true;
    mount(f);
    await click("Start");
    expect(heading("What would you like help with?")).toBeTruthy();
    expect(screen.getByText(/Couldn't save your progress/)).toBeTruthy();
  });

  it("without server state it works from memory and keeps the old flag at the model step", async () => {
    const f = fake();
    mount(f, vi.fn(), null);
    await click("Start");
    await click("Skip");
    await click("Continue");
    await click("Skip for now");   // model
    expect(window.localStorage.getItem(MODEL_STEP_DONE)).toBe("done");
    expect(f.posts).toHaveLength(0);
  });

  it("Back goes to the previous step", async () => {
    mount(fake());
    await click("Start");
    await click("Back");
    expect(heading(`Welcome to ${BRAND.assistant}`)).toBeTruthy();
  });

  it("Open AI Hub leaves setup unfinished and opens the section", async () => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done" }, resume_at: "model", level: "advanced" } });
    const onFinish = mount(f);
    await flush();
    await click("Advanced");
    await click("Open AI Hub");
    expect(onFinish).toHaveBeenCalledWith("ai-hub");
    expect(f.state.completed).toBe(false);
  });
});

describe("choose your AI", () => {
  const at = (level: SetupStatus["level"], intents: SetupStatus["intents"] = []) =>
    fake({ status: { level, intents, steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done" }, resume_at: "model" } });

  it("labels the choices Fast, Smart and Advanced Intelligence with size and offline badges", async () => {
    mount(at("standard"));
    const group = within(await screen.findByRole("radiogroup", { name: "Recommended models for everyday use" }));
    const cards = group.getAllByRole("radio").map(r => r.closest("label")!.textContent!);
    expect(cards[0]).toContain("Fast");
    expect(cards[0]).toContain("Qwen3.5 0.8B");
    expect(cards[0]).toContain("Works offline");
    expect(cards[0]).toMatch(/\d+(\.\d+)? GB download/);
    expect(cards[1]).toContain("Smart");
    expect(cards[1]).toContain("Already on this PC");
  });

  it("Easy shows one recommendation and no technical numbers or Advanced section", async () => {
    mount(at("easy"));
    const group = within(await screen.findByRole("radiogroup", { name: "Recommended models for everyday use" }));
    expect(group.getAllByRole("radio")).toHaveLength(1);
    expect(screen.queryByText(/This PC:/)).toBeNull();
    expect(screen.queryByText(/billion parameters/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Advanced" })).toBeNull();
  });

  it("starting a download needs the confirmation and then moves to Prepare", async () => {
    const f = at("standard");
    f.hub.models.find(m => m.id === "qwen3.5-9b")!.installed = false;
    f.downloads = [running(1)];
    mount(f);
    await screen.findByRole("radiogroup", { name: "Recommended models for everyday use" });
    fireEvent.click(screen.getByRole("radio", { name: "Qwen3.5 0.8B" }));
    await click("Download and continue");
    expect(confirmAsk).toHaveBeenCalled();
    expect(f.posts.find(p => p.path === "/api/v1/ai-hub/downloads")?.body).toEqual({ action: "start", model: "qwen3.5-0.8b", confirmed: true });
    expect(heading("Prepare your AI")).toBeTruthy();
    expect(steps(f)).toContain("model:done");
  });

  it("a coding intent preselects the coding model without downloading it", async () => {
    const f = at("standard", ["code"]);
    f.hub.models.find(m => m.id === "qwen2.5-coder-7b")!.installed = false;
    mount(f);
    await screen.findByRole("radiogroup", { name: "Recommended models for everyday use" });
    expect((screen.getByRole("radio", { name: /Qwen2.5 Coder 7B/ }) as HTMLInputElement).checked).toBe(false);  // the installed 9B wins when present
    expect(f.posts.filter(p => p.path.endsWith("/downloads"))).toHaveLength(0);
  });
});

describe("prepare your AI", () => {
  const at = (downloads: ReturnType<typeof running>[]) =>
    fake({ downloads, status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done", model: "done" }, resume_at: "prepare" } });

  it("shows real progress, then Stop, then Resume (retry from the partial download)", async () => {
    const f = at([running(40)]);
    mount(f);
    await flush();
    expect(screen.getByRole("progressbar", { name: "Download progress" })).toBeTruthy();
    expect(screen.getByText("40%")).toBeTruthy();
    await click("Stop download");
    expect(f.posts.at(-1)?.body).toEqual({ action: "cancel" });
    expect(screen.getByText(/download is stopped/)).toBeTruthy();
    await click("Resume");
    expect(f.posts.at(-1)?.body).toEqual({ action: "retry", confirmed: true });
    expect(screen.getByText("41%")).toBeTruthy();
  });

  it("a lost connection says paused and offers Resume; the raw error stays under Details", async () => {
    const f = at([{ ...running(30), running: false, state: "failed", status: "failed", error: "Get https://registry.ollama.ai: dial tcp: connection refused or timed out" }]);
    mount(f);
    await flush();
    expect(screen.getByText(/Download paused: no connection/)).toBeTruthy();
    expect(screen.queryByText(/dial tcp/)).toBeNull();
    await click("Details");
    expect(screen.getByText(/dial tcp/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Resume" })).toBeTruthy();
  });

  it("not enough disk space never offers Resume, only a smaller AI", async () => {
    const f = at([{ ...running(0), running: false, state: "failed", status: "failed", error: "Not enough disk space: Qwen needs about 7.0 GB free, 2.0 GB is free." }]);
    mount(f);
    await flush();
    expect(screen.getByText(/isn't enough free space/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    await click("Choose a smaller AI");
    expect(heading("Choose your AI model")).toBeTruthy();
    expect(steps(f)).toContain("model:pending");
  });

  it("when the download finishes it selects the model and continues", async () => {
    const f = at([{ ...running(100), running: false, state: "done", status: "success" }]);
    f.hub.selected = "qwen3.5:9b";
    f.hub.models.find(m => m.id === "qwen3.5-0.8b")!.installed = true;
    mount(f);
    await flush(); await flush();
    expect(screen.getByText(/Qwen3.5 0.8B is ready on this PC/)).toBeTruthy();
    expect(f.posts.find(p => p.path === "/api/v1/models/choice")?.body).toEqual({ action: "select", model: "qwen3.5:0.8b" });
    await click("Continue");
    expect(steps(f)).toContain("prepare:done");
  });

  it("with nothing downloading it explains Reflex mode and offers to choose an AI", async () => {
    const f = at([idle]);
    f.hub.models.forEach(m => { m.installed = false; });
    mount(f);
    await flush(); await flush();
    expect(screen.getByText(/Nothing is downloading/)).toBeTruthy();
    expect(screen.getByText(/Reflex mode/)).toBeTruthy();
  });

  it("classifies errors into plain sentences with no terminal command", () => {
    expect(classify({ error: "Not enough disk space", state: "failed" }).kind).toBe("disk");
    expect(classify({ error: "connection reset", state: "failed" }).kind).toBe("network");
    expect(classify({ error: "could not reach ollama", state: "failed" }).kind).toBe("engine");
    expect(classify({ error: null, state: "cancelled" }).kind).toBe("stopped");
    expect(classify({ error: "weird", state: "failed" }).kind).toBe("other");
    for (const error of ["x", "ollama", "disk space", "timeout"]) expect(classify({ error, state: "failed" }).text).not.toMatch(/Start-ScheduledTask|PowerShell|terminal|cmd/i);
  });
});

describe("check your computer", () => {
  it("says in plain words whether this PC can run an AI, from the real values", async () => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done" }, resume_at: "check" } });
    mount(f);
    await flush();
    expect(screen.getByText(/this PC can run a smart AI comfortably/)).toBeTruthy();
    expect(screen.getByText(/NVIDIA GeForce RTX 4070/)).toBeTruthy();
  });

  it("a failed read says so and still lets the person continue", async () => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done" }, resume_at: "check" } });
    (f.client.request as ReturnType<typeof vi.fn>).mockImplementation(async () => { throw new Error("down"); });
    mount(f);
    await flush();
    expect(screen.getByText(/Could not check this PC/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
  });

  it("verdict follows the fit classes", () => {
    expect(verdict(HUB)).toBe("good");
    expect(verdict({ ...HUB, reflex_only: true })).toBe("none");
    const none = structuredClone(HUB);
    none.models.forEach(m => { m.fit.class = "insufficient_memory"; });
    expect(verdict(none)).toBe("none");
  });
});

describe("voice", () => {
  const at = (open: () => Promise<{ level: () => number; stop: () => void; device?: string }>) => {
    const f = fake({ status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done", model: "skipped", prepare: "skipped" }, resume_at: "voice" } });
    render(<SetupWizard client={f.client} initial={f.state} onFinish={vi.fn()} openMeter={open} />);
    return f;
  };

  it("shows a live level, hears the person and stops the microphone", async () => {
    vi.useFakeTimers();
    const stop = vi.fn();
    let level = 0;
    at(async () => ({ level: () => level, stop, device: "Headset" }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Test microphone" })); });
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    expect(screen.getByText(/Say something/)).toBeTruthy();
    level = 0.4;
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(screen.getByText(/I can hear you on Headset/)).toBeTruthy();
    expect(screen.getByRole("meter", { name: "Microphone level" }).getAttribute("aria-valuenow")).toBe("40");
    expect(stop).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
  });

  it("silence after a few seconds points at the Windows microphone settings", async () => {
    vi.useFakeTimers();
    at(async () => ({ level: () => 0, stop: vi.fn() }));
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Test microphone" })); });
    await act(async () => { await vi.advanceTimersByTimeAsync(6500); });
    expect(screen.getByText(/I didn't hear anything/)).toBeTruthy();
    expect(screen.getByText(/Privacy & security/)).toBeTruthy();
  });

  it("a blocked microphone is explained and Skip still works", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Windows NT 10.0");
    const f = at(async () => { throw new Error("permission denied"); });
    await click("Test microphone");
    expect(screen.getByText("permission denied")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open Windows microphone settings" })).toBeTruthy();
    await click("Skip for now");
    expect(steps(f)).toContain("voice:skipped");
  });

  it("mentions the real wake phrase only and never offers a different one", () => {
    at(async () => ({ level: () => 0, stop: vi.fn() }));
    expect(screen.getByText(new RegExp(`wake phrase is .${BRAND.wakePhrase}.`))).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/Hey Jarvis/);
  });
});

describe("first conversation, privacy and ready", () => {
  const at = (resume: SetupStatus["resume_at"], over: Partial<SetupStatus> = {}, reply?: string) =>
    fake({ reply, status: { steps: { ...freshStatus().steps, welcome: "done", intent: "done", check: "done", model: "done", prepare: "done", voice: "done", phone: "skipped", privacy: "done", ...over.steps }, resume_at: resume, ...over } });

  it("an empty answer is not success: no Continue, Reflex explained, link back to the AI step, never a made-up reply", async () => {
    const f = at("chat", {}, "   ");
    mount(f);
    await click("Send");
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
    expect(screen.getByText(/Reflex mode/)).toBeTruthy();
    await click("Choose an AI");
    expect(heading("Choose your AI model")).toBeTruthy();
  });

  it("a chat error is shown as the error", async () => {
    const f = at("chat");
    f.chat.mockRejectedValueOnce(new Error("The local AI is not running."));
    mount(f);
    await click("Send");
    expect(screen.getByText(/The local AI is not running/)).toBeTruthy();
    expect(screen.queryByText(/I can open apps/)).toBeNull();
  });

  it("explains privacy a little at a time", async () => {
    mount(at("privacy"));
    expect(screen.getByText(/runs on this PC\. Your conversations/)).toBeTruthy();
    expect(screen.queryByText(/Safe: Look but don't touch/)).toBeNull();
    await click(/What .* can do, and when it asks first/);
    expect(screen.getByText(/Safe: Look but don't touch/)).toBeTruthy();
    expect(screen.getByText(/Windows does not show permission pop-ups/)).toBeTruthy();
  });

  it("the ready screen reports what really happened and points the tour at real sections", async () => {
    const f = at("ready", { status: undefined } as never);
    f.state.facts = { selected_model: "qwen3.5:4b", paired_devices: 1 };
    f.state.steps.phone = "done";
    const onFinish = mount(f);
    expect(screen.getByText("Your AI: qwen3.5:4b, on this PC.")).toBeTruthy();
    expect(screen.getByText(/1 phone or device connected/)).toBeTruthy();
    await click(`Open ${BRAND.help}`);
    expect(onFinish).toHaveBeenCalledWith("help");
  });

  it("without an installed AI the ready screen says Reflex mode instead of naming a model", () => {
    const f = at("ready");
    f.state.steps.prepare = "skipped";
    mount(f);
    expect(screen.queryByText(/Your AI:/)).toBeNull();
    expect(screen.getByText(/No AI installed yet/)).toBeTruthy();
  });

  it("Easy gets a shorter tour", () => {
    mount(at("ready", { level: "easy" }));
    expect(screen.queryByRole("button", { name: "Open AI Hub" })).toBeNull();
    expect(screen.getByRole("button", { name: "Open Ask Iris" })).toBeTruthy();
  });
});
