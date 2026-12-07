// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { LiveJob, LiveSetupStatus } from "../liveSetup";
import { confirmAsk } from "../ui/ask";
import LiveSetup from "./LiveSetup";
import Onboarding from "./Onboarding";
import { BRAND } from "../branding";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));

const missing = { state: "missing", origin: null } as const;
const plan: LiveSetupStatus["plan"] = {
  steps: [], downloads: [], places: { server: "s", config: "c", packages: "p" },
  licences: ["LiveKit server: Apache-2.0", "livekit-local-inference: LiveKit Model License"], notes: [],
};

function status(job: Partial<LiveJob> = {}, extra: Partial<LiveSetupStatus> = {}): LiveSetupStatus {
  return {
    job: { phase: "idle", ...job },
    components: { server: missing, packages: missing, config: missing },
    ready: false, enabled: false, removable: false, plan, ...extra,
  };
}

function client(replies: (LiveSetupStatus | Error)[]) {
  const queue = [...replies];
  const request = vi.fn(async (_path: string, init: RequestInit = {}) => {
    if (init.method === "POST") return {};
    const next = queue.length > 1 ? queue.shift()! : queue[0];
    if (next instanceof Error) throw next;
    return structuredClone(next);
  });
  return { request, jarvis: { request } as unknown as JarvisClient };
}

const posts = (request: ReturnType<typeof vi.fn>) =>
  request.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST")
    .map(([, init]) => JSON.parse((init as RequestInit).body as string));

beforeEach(() => vi.mocked(confirmAsk).mockResolvedValue(true));
afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });

it("says what will be downloaded, the licences and that the server is unsigned, and that it is optional", async () => {
  const { jarvis } = client([status()]);
  render(<LiveSetup client={jarvis} />);
  expect(await screen.findByText(/about 20 MB/)).toBeTruthy();
  expect(screen.getByText(/not code-signed by LiveKit/)).toBeTruthy();
  expect(screen.getByText("LiveKit server: Apache-2.0")).toBeTruthy();
  expect(screen.getByText(/LiveKit Model License/)).toBeTruthy();
  expect(screen.getByText("Optional")).toBeTruthy();
  expect(screen.getAllByText("Not installed")).toHaveLength(3);
});

it("downloads nothing until the user confirms; declining sends nothing", async () => {
  const { jarvis, request } = client([status()]);
  render(<LiveSetup client={jarvis} />);
  const button = await screen.findByRole("button", { name: `Set up ${BRAND.live}` });
  vi.mocked(confirmAsk).mockResolvedValueOnce(false);
  await act(async () => { fireEvent.click(button); });
  expect(posts(request)).toEqual([]);
  await act(async () => { fireEvent.click(button); });
  expect(posts(request)).toEqual([{ action: "start", confirmed: true }]);
  expect(vi.mocked(confirmAsk).mock.calls[0][0]).toMatch(/SHA-256/);
});

it("polls while running, shows progress, and stops polling when done", async () => {
  vi.useFakeTimers();
  const running = status({ phase: "running", percent: 40, step: "packages", detail: "a few minutes",
    steps: [{ id: "download", label: "Downloading the LiveKit server", state: "done" },
      { id: "packages", label: "Installing the voice packages", state: "running" }] });
  const done = status({ phase: "done", steps: [{ id: "download", label: "Downloading the LiveKit server", state: "done" }] },
    { ready: true, removable: true });
  const { jarvis, request } = client([running, running, done]);
  render(<LiveSetup client={jarvis} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(10); });
  expect(screen.getByRole("progressbar", { name: `${BRAND.live} setup progress` }).getAttribute("aria-valuenow")).toBe("40");
  expect(screen.getByText("Installing the voice packages…")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Cancel" })).toBeTruthy();
  await act(async () => { await vi.advanceTimersByTimeAsync(3200); });
  expect(screen.getByText(`${BRAND.live} is set up and tested.`)).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getByRole("button", { name: "Remove" })).toBeTruthy();
  const calls = request.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(request.mock.calls.length).toBe(calls);
});

it("Cancel sends an unconfirmed cancel", async () => {
  const { jarvis, request } = client([status({ phase: "running", percent: 5 })]);
  render(<LiveSetup client={jarvis} />);
  const cancel = await screen.findByRole("button", { name: "Cancel" });
  await act(async () => { fireEvent.click(cancel); });
  expect(posts(request)).toEqual([{ action: "cancel", confirmed: false }]);
});

it("Remove asks first and sends a confirmed remove", async () => {
  const { jarvis, request } = client([status({}, { removable: true, ready: true })]);
  render(<LiveSetup client={jarvis} />);
  const remove = await screen.findByRole("button", { name: "Remove" });
  vi.mocked(confirmAsk).mockResolvedValueOnce(false);
  await act(async () => { fireEvent.click(remove); });
  expect(posts(request)).toEqual([]);
  await act(async () => { fireEvent.click(remove); });
  expect(posts(request)).toEqual([{ action: "remove", confirmed: true }]);
});

it("shows a failed setup in plain words and a status read error", async () => {
  const { jarvis } = client([status({ phase: "error", error: "The download took too long and was stopped." })]);
  render(<LiveSetup client={jarvis} />);
  expect((await screen.findByRole("alert")).textContent).toContain("took too long");
  cleanup();
  const broken = client([new Error(`${BRAND.assistant} returned 500.`)]);
  render(<LiveSetup client={broken.jarvis} />);
  expect((await screen.findByRole("alert")).textContent).toContain(`${BRAND.assistant} returned 500.`);
});

it("shows an error when starting is refused", async () => {
  const { jarvis, request } = client([status()]);
  request.mockImplementation(async (_path: string, init: RequestInit = {}) => {
    if (init.method === "POST") throw new Error(`${BRAND.assistant} is paused. Tap Resume first.`);
    return status();
  });
  render(<LiveSetup client={jarvis} />);
  const begin = await screen.findByRole("button", { name: `Set up ${BRAND.live}` });
  await act(async () => { fireEvent.click(begin); });
  expect((await screen.findByRole("alert")).textContent).toContain("paused");
});

it("onboarding: Skip works, never downloads, and the step is clearly optional", async () => {
  const { jarvis, request } = client([status()]);
  const onDone = vi.fn();
  render(<Onboarding checks={[]} onRetry={vi.fn()} liveSetup={{ client: jarvis, onDone }} />);
  expect(await screen.findByText("Optional")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(posts(request)).toEqual([]);
});

it(`onboarding: Skip still works when ${BRAND.assistant} cannot be asked, and a finished setup says Continue`, async () => {
  const broken = client([new Error("Failed to fetch")]);
  const onDone = vi.fn();
  render(<Onboarding checks={[]} onRetry={vi.fn()} liveSetup={{ client: broken.jarvis, onDone }} />);
  fireEvent.click(await screen.findByRole("button", { name: "Skip for now" }));
  expect(onDone).toHaveBeenCalled();
  cleanup();
  const ready = client([status({ phase: "done" }, { ready: true, removable: true })]);
  render(<Onboarding checks={[]} onRetry={vi.fn()} liveSetup={{ client: ready.jarvis, onDone }} />);
  expect(await screen.findByRole("button", { name: "Continue" })).toBeTruthy();
});
