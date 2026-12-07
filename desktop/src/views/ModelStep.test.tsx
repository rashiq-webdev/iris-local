// @vitest-environment jsdom
import { BRAND } from "../branding";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { Download, HubView } from "../aiHub";
import { confirmAsk } from "../ui/ask";
import Onboarding from "./Onboarding";
import { HUB } from "./aiHubFixture";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
const root = "/api/v1/ai-hub";

function setup(options: { initial?: HubView; unreachable?: boolean; polls?: Download[] } = {}) {
  const view = structuredClone(options.initial ?? HUB);
  const polls = [...(options.polls ?? [])];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    if (path === root && init.method === "GET") {
      if (options.unreachable) throw new Error("Failed to fetch");
      return structuredClone(view);
    }
    if (path === `${root}/downloads` && init.method === "GET") {
      return { download: polls.shift() ?? view.download, history: [] };
    }
    if (path === `${root}/downloads` && init.method === "POST") return { ok: true };
    throw new Error(`Unexpected ${init.method} ${path}`);
  });
  const onDone = vi.fn();
  render(<Onboarding checks={[]} onRetry={vi.fn()}
    chooseModel={{ client: { request } as unknown as JarvisClient, onDone }} />);
  return { request, onDone };
}

afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });

const everyday = () => screen.findByRole("radiogroup", { name: "Recommended models for everyday use" });
const posts = (request: ReturnType<typeof vi.fn>) =>
  request.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST");

it("shows this PC and the top three everyday models, marking and preselecting the installed one", async () => {
  setup();
  const group = within(await everyday());
  const radios = group.getAllByRole("radio") as HTMLInputElement[];
  expect(radios.map(r => r.closest("label")!.querySelector("strong")!.textContent))
    .toEqual(["Qwen3.5 9B", "Qwen3.5 4B", "Qwen3.5 0.8B"]);
  expect(radios.map(r => r.checked)).toEqual([true, false, false]);
  expect(group.getAllByText("Installed — ready")).toHaveLength(1);
  expect(screen.getByText(/NVIDIA GeForce RTX 4070 Laptop GPU with 5\.7 GB of graphics memory free for AI/))
    .toBeTruthy();
  expect(screen.getByText(/31\.7 GB RAM · 313\.9 GB free disk space/)).toBeTruthy();
  expect(group.getAllByText("Runs fully on the graphics card")).toHaveLength(3);
  expect(group.getByText(/3\.3 GB download/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Use installed model" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Download and continue" })).toBeNull();
});

it("uses the installed everyday model without changing anything", async () => {
  const { request, onDone } = setup();
  await everyday();
  fireEvent.click(screen.getByRole("button", { name: "Use installed model" }));
  expect(onDone).toHaveBeenCalledWith();
  expect(posts(request)).toHaveLength(0);
});

it("skips without any network call", async () => {
  const { request, onDone } = setup({ unreachable: true });
  fireEvent.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(onDone).toHaveBeenCalledTimes(1);
  // Only the initial hub read happened (it fails here); skipping itself sends nothing.
  expect(request.mock.calls.every(([path]) => path === root)).toBe(true);
  expect(posts(request)).toHaveLength(0);
  await act(async () => undefined);
});

it.each([false, true])("asks before downloading (confirmed: %s) and posts only on yes", async allow => {
  vi.mocked(confirmAsk).mockResolvedValue(allow);
  const { request, onDone } = setup();
  fireEvent.click(within(await everyday()).getByRole("radio", { name: "Qwen3.5 4B" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Download and continue" })); });
  expect(confirmAsk).toHaveBeenCalledWith(expect.stringMatching(/3\.3 GB download.*Apache-2\.0 \(commercial use allowed\)/),
    expect.objectContaining({ title: "Download Qwen3.5 4B?", action: "Download" }));
  const sent = posts(request);
  if (!allow) {
    expect(sent).toHaveLength(0);
    expect(screen.queryByRole("progressbar")).toBeNull();
    return;
  }
  expect(sent).toHaveLength(1);
  expect(sent[0][0]).toBe(`${root}/downloads`);
  expect(JSON.parse((sent[0][1] as RequestInit).body as string))
    .toEqual({ action: "start", model: "qwen3.5-4b", confirmed: true });
  expect(screen.getByRole("progressbar", { name: "Download progress" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(onDone).toHaveBeenCalled();
});

it("flags a non-commercial licence in the confirmation and on the card", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(false);
  const initial = { ...structuredClone(HUB), recommendations: { ...HUB.recommendations, balanced: ["qwen2.5-coder-3b"] } };
  setup({ initial });
  const card = within(await everyday());
  expect(card.getByText("Non-commercial use only")).toBeTruthy();
  fireEvent.click(card.getByRole("radio", { name: "Qwen2.5 Coder 3B" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Download and continue" })); });
  expect(confirmAsk).toHaveBeenCalledWith(expect.stringContaining("non-commercial use only"), expect.anything());
});

it("shows progress for a download that is already running and lets the user carry on", async () => {
  const running: Download = {
    ...HUB.download, model: "qwen3.5-4b", id: "qwen3.5-4b", name: "Qwen3.5 4B", running: true,
    state: "downloading", status: "downloading", completed: 1e9, total: 3.3e9, percent: 30,
  };
  setup({ initial: { ...structuredClone(HUB), download: running } });
  const bar = await screen.findByRole("progressbar", { name: "Download progress" });
  expect(bar.getAttribute("aria-valuenow")).toBe("30");
  expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
});

it("explains Reflex mode when the hub can't be reached, and still lets the user continue", async () => {
  const { onDone } = setup({ unreachable: true });
  expect((await screen.findByText(/quick commands \(Reflex mode\)/)).textContent).toContain("couldn't check");
  expect(screen.queryByRole("radiogroup")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Skip for now" }));
  expect(onDone).toHaveBeenCalled();
});

it("explains Reflex mode when the hub reports reflex_only", async () => {
  setup({ initial: { ...structuredClone(HUB), reflex_only: true } });
  await everyday();
  expect(screen.getByText(new RegExp(`Until a model is installed, ${BRAND.assistant} uses quick commands \\(Reflex mode\\)`))).toBeTruthy();
});

it("shows every purpose under Advanced and opens the AI Hub", async () => {
  const { onDone } = setup();
  await everyday();
  fireEvent.click(screen.getByRole("button", { name: "Advanced" }));
  expect(screen.getByRole("button", { name: "Advanced" }).getAttribute("aria-expanded")).toBe("true");
  const coding = within(screen.getByRole("radiogroup", { name: /^Coding/ }));
  expect(coding.getByRole("radio", { name: "Qwen2.5 Coder 7B" })).toBeTruthy();
  expect(within(screen.getByRole("radiogroup", { name: /^Deep/ })).getByText(/split between the graphics card and RAM/))
    .toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open AI Hub" }));
  expect(onDone).toHaveBeenCalledWith("ai-hub");
});
