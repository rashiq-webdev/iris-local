// @vitest-environment jsdom
// Runs the phone page's real lock-screen viewer code (cut out of voice_call.html) against a fake network and clock.
// @ts-nocheck  (this one test reads a file with Node; the app's tsconfig has no Node types, and `npm run build` runs tsc first)
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BRAND } from "./branding";

// The server fills the name placeholders in when it serves the page (jarvis_server/pages.py render_brand); do the same here.
const html = readFileSync(resolve(process.cwd(), "..", "voice_call.html"), "utf8")
  .replaceAll("@@ASSISTANT_TA@@", BRAND.assistantTamil).replaceAll("@@ASSISTANT@@", BRAND.assistant);

const START = "// ---- view the PC's lock screen or a Windows permission prompt (UAC)";
const END = '$("lockViewHide").addEventListener("click", () => setLockView(false, ""));';
const code = html.slice(html.indexOf(START), html.indexOf(END) + END.length);

type Reply = { ok: boolean; status: number; headers: { get: (name: string) => string | null };
  blob: () => Promise<{ type: string }>; json: () => Promise<unknown> };

function reply(status: number, extra: { type?: string; retry?: string; body?: unknown } = {}): Reply {
  return { ok: status >= 200 && status < 300, status, headers: { get: (n) => (n.toLowerCase() === "retry-after" ? extra.retry ?? null : null) },
    blob: async () => ({ type: extra.type ?? "image/jpeg" }), json: async () => extra.body ?? {} };
}

function setup() {
  document.body.innerHTML = '<div id="lockView" hidden><span id="lockViewNote"></span><button id="lockViewHide"></button>' +
    '<img id="lockImg"></div><button id="bannerView"></button>';
  const created: string[] = [], revoked: string[] = [];
  let counter = 0;
  const urls = { createObjectURL: () => { const u = "blob:test/" + ++counter; created.push(u); return u; },
    revokeObjectURL: (u: string) => { revoked.push(u); } };
  const fake = { hidden: false, addEventListener: () => undefined };
  const calls: { signal: AbortSignal }[] = [];
  let next: (init: { signal: AbortSignal }) => Promise<Reply> = async () => reply(200);
  const fetchMock = (_url: string, init: { signal: AbortSignal }) => {
    calls.push(init);
    return next(init);
  };
  const api = new Function("$", "URL", "fetch", "document", "AbortController", code +
    "\nreturn { setLockView, offer: (v) => { lockViewOffered = v; }, on: () => lockViewOn };")(
    (id: string) => document.getElementById(id), urls, fetchMock, fake, AbortController) as {
      setLockView: (on: boolean, note?: string) => void; offer: (v: boolean) => void; on: () => boolean };
  return { api, calls, created, revoked, fake, answer: (fn: typeof next) => { next = fn; },
    img: () => document.getElementById("lockImg") as HTMLImageElement,
    note: () => document.getElementById("lockViewNote")!.textContent ?? "",
    box: () => document.getElementById("lockView") as HTMLElement };
}

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

describe("the phone's lock screen viewer", () => {
  it("shows a frame and keeps asking about once a second", async () => {
    const t = setup();
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.calls.length).toBe(1);
    expect(t.img().getAttribute("src")).toBe("blob:test/1");
    expect(t.box().hidden).toBe(false);
    await vi.advanceTimersByTimeAsync(1100);
    expect(t.calls.length).toBe(2);
    expect(t.revoked).toEqual(["blob:test/1"]);  // the old picture is let go as the new one arrives
    expect(t.img().getAttribute("src")).toBe("blob:test/2");
  });

  it("a second tap does not start a second loop", async () => {
    const t = setup();
    t.api.setLockView(true);
    t.api.setLockView(true);
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.calls.length).toBe(1);
    await vi.advanceTimersByTimeAsync(3300);
    expect(t.calls.length).toBe(4);  // one per ~1.1 s, not three at a time
  });

  it("Hide then View quickly leaves one loop, and a slow answer to the old one is ignored", async () => {
    const t = setup();
    let release: (r: Reply) => void = () => undefined;
    t.answer(() => new Promise<Reply>((done) => { release = done; }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.calls.length).toBe(1);
    t.api.setLockView(false, "");
    t.answer(async () => reply(200));
    t.api.setLockView(true);
    release(reply(200));  // the first request finally answers, after it was cancelled
    await vi.advanceTimersByTimeAsync(0);
    expect(t.calls[0].signal.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(2200);
    expect(t.calls.length).toBe(1 + 1 + 2);  // the old one, the new loop's first, then two more in 2.2 s
  });

  it("after Hide nothing is shown, kept or asked for", async () => {
    const t = setup();
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    t.api.setLockView(false, "");
    expect(t.img().hasAttribute("src")).toBe(false);
    expect(t.revoked).toContain("blob:test/1");
    expect(t.box().hidden).toBe(true);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(t.calls.length).toBe(1);
  });

  it("a frame that arrives after Hide is thrown away", async () => {
    const t = setup();
    let release: (r: Reply) => void = () => undefined;
    t.answer(() => new Promise<Reply>((done) => { release = done; }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    t.api.setLockView(false, "");
    release(reply(200));
    await vi.advanceTimersByTimeAsync(0);
    expect(t.img().hasAttribute("src")).toBe(false);
    expect(t.created).toEqual([]);
  });

  it("429 waits as long as the PC asks", async () => {
    const t = setup();
    t.answer(async () => reply(429, { retry: "5" }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(4900);
    expect(t.calls.length).toBe(1);
    await vi.advanceTimersByTimeAsync(200);
    expect(t.calls.length).toBe(2);
  });

  it("a refusal stops the view and says why, without asking again", async () => {
    const t = setup();
    t.answer(async () => reply(403, { body: { error: "This device isn't allowed.", reason: "forbidden" } }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.api.on()).toBe(false);
    expect(t.note()).toBe("This device isn't allowed.");
    expect(t.box().hidden).toBe(false);  // the note stays visible
    await vi.advanceTimersByTimeAsync(10_000);
    expect(t.calls.length).toBe(1);
  });

  it("'not locked' and 'off' give their own plain messages and stop", async () => {
    for (const [reason, text, status] of [["not_locked", "The PC isn't locked now.", 409],
      ["off", `Viewing the lock screen is off. Turn it on in ${BRAND.assistant} Desktop > Settings.`, 403]] as const) {
      const t = setup();
      t.answer(async () => reply(status, { body: { reason, error: "x" } }));
      t.api.setLockView(true);
      await vi.advanceTimersByTimeAsync(0);
      expect(t.note()).toBe(text);
      expect(t.api.on()).toBe(false);
    }
  });

  it("a server hiccup is retried a few times, then given up", async () => {
    const t = setup();
    t.answer(async () => reply(502, { body: { reason: "failed", error: "No frame." } }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.api.on()).toBe(true);
    await vi.advanceTimersByTimeAsync(3000);
    await vi.advanceTimersByTimeAsync(3000);
    expect(t.api.on()).toBe(true);
    await vi.advanceTimersByTimeAsync(3000);
    expect(t.api.on()).toBe(false);
    expect(t.calls.length).toBe(4);
    expect(t.note()).toBe("No frame.");
  });

  it("a reply that is not a picture is never shown", async () => {
    const t = setup();
    t.answer(async () => reply(200, { type: "text/html" }));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.img().hasAttribute("src")).toBe(false);
    expect(t.created).toEqual([]);
    expect(t.api.on()).toBe(true);  // it tries again later
  });

  it("a request that hangs is cut off after eight seconds and the loop goes on", async () => {
    const t = setup();
    t.answer((init) => new Promise<Reply>((_, reject) => init.signal.addEventListener("abort", () => reject(new Error("aborted")))));
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(7900);
    expect(t.calls[0].signal.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(200);
    expect(t.calls[0].signal.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(3100);
    expect(t.calls.length).toBe(2);
  });

  it("while the page is hidden it does not ask the PC and drops the picture", async () => {
    const t = setup();
    t.api.setLockView(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.img().hasAttribute("src")).toBe(true);
    t.fake.hidden = true;
    await vi.advanceTimersByTimeAsync(1100);
    expect(t.img().hasAttribute("src")).toBe(false);
    const before = t.calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(t.calls.length).toBe(before);
    t.fake.hidden = false;
    await vi.advanceTimersByTimeAsync(2100);
    expect(t.calls.length).toBe(before + 1);  // and it carries on when the page returns
  });
});
