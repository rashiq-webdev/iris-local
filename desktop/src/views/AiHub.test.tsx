// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type JarvisClient } from "../api";
import type { Download, HubView } from "../aiHub";
import { confirmAsk } from "../ui/ask";
import AiHub from "./AiHub";
import { HUB } from "./aiHubFixture";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
const root = "/api/v1/ai-hub";

function setup(options: { initial?: HubView; polls?: Download[]; postError?: string } = {}) {
  let view = structuredClone(options.initial ?? HUB);
  const polls = [...(options.polls ?? [])];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    if (path === root && init.method === "GET") return structuredClone(view);
    if (path === `${root}/downloads` && init.method === "GET") {
      view = { ...view, download: polls.shift() ?? view.download };
      return { download: structuredClone(view.download), history: [] };
    }
    if (path === `${root}/downloads` && init.method === "POST") {
      if (options.postError) throw new ApiError(409, options.postError);
      return { ok: true };
    }
    throw new Error(`Unexpected ${init.method} ${path}`);
  });
  render(<AiHub client={{ request } as unknown as JarvisClient} />);
  return request;
}

afterEach(() => { cleanup(); vi.useRealTimers(); vi.resetAllMocks(); });

async function explore() {
  fireEvent.click(await screen.findByRole("tab", { name: /Explore models/ }));
}

it("shows this PC, the first recommendation for each purpose, and protects the everyday model", async () => {
  setup();
  expect(await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU")).toBeTruthy();
  expect(screen.getByText("31.7 GB RAM")).toBeTruthy();
  const expected = {
    Voice: "Qwen3.5 9B", Everyday: "Qwen3.5 9B", Lite: "Qwen3.5 0.8B",
    Coding: "Qwen2.5 Coder 7B", Deep: "Gemma 4 26B (MoE)",
  };
  for (const [name, model] of Object.entries(expected)) {
    expect(within(screen.getByRole("article", { name })).getByText(model)).toBeTruthy();
  }
  const remove = screen.getByRole("button", { name: "Delete Qwen3.5 9B" }) as HTMLButtonElement;
  expect(remove.disabled).toBe(true);
  expect(remove.title).toBe("In use by Jarvis");
});

it("filters the catalog and keeps the detail panel on a visible model", async () => {
  setup();
  await explore();
  const selectRow = (name: string) => screen.getByRole("button", { name: new RegExp(`^${name}`) });
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "coder" } });
  expect(screen.getByText("Showing 2 of 8 models")).toBeTruthy();
  fireEvent.click(selectRow("Qwen2.5 Coder 7B"));
  const model = HUB.models.find(m => m.id === "qwen2.5-coder-7b")!;
  const panel = within(screen.getByRole("complementary", { name: model.name }));
  expect(panel.getByText(model.fit.reasons[0])).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Reset filters" }));
  const segments = within(screen.getByRole("group", { name: "Filter models" }));
  fireEvent.click(segments.getByRole("button", { name: "Installed" }));
  expect(screen.getByText("Showing 2 of 8 models")).toBeTruthy();
  expect(selectRow("Qwen3.5 2B")).toBeTruthy();
  expect(selectRow("Qwen3.5 9B")).toBeTruthy();
  fireEvent.click(segments.getByRole("button", { name: "All" }));
  fireEvent.change(screen.getByRole("combobox", { name: "Licence" }), { target: { value: "Non-commercial" } });
  expect(screen.getByText("Showing 1 of 8 models")).toBeTruthy();
  expect(selectRow("Qwen2.5 Coder 3B")).toBeTruthy();
});

it.each([false, true])("honours download confirmation %s", async allow => {
  vi.mocked(confirmAsk).mockResolvedValue(allow);
  const request = setup();
  const card = within(await screen.findByRole("article", { name: "Lite" }));
  await act(async () => { fireEvent.click(card.getByRole("button", { name: "Download" })); });
  expect(confirmAsk).toHaveBeenCalledWith(
    "1.3 GB from the Ollama library. Licence: Apache-2.0 (commercial use allowed). " +
    "About 1.5 GB of graphics memory when it runs. 314 GB free on this PC.",
    { title: "Download Qwen3.5 0.8B?", action: "Download" },
  );
  const posts = request.mock.calls.filter(([, init]) => init?.method === "POST");
  expect(posts).toHaveLength(allow ? 1 : 0);
  if (allow) {
    expect(posts[0][0]).toBe(`${root}/downloads`);
    expect(JSON.parse(String(posts[0][1]?.body))).toEqual({
      action: "start", model: "qwen3.5-0.8b", confirmed: true,
    });
  }
});

it("renders a server error beside the action", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  setup({ postError: "Ollama is offline." });
  const card = within(await screen.findByRole("article", { name: "Coding" }));
  fireEvent.click(card.getByRole("button", { name: "Download" }));
  await waitFor(() => expect(card.getByRole("alert").textContent).toBe("Ollama is offline."));
});

it("polls only download status while running, then refreshes the hub once", async () => {
  vi.useFakeTimers();
  const active = { ...HUB.download, running: true, state: "running", status: "pulling layers" };
  const request = setup({
    initial: { ...HUB, history: [], download: active },
    polls: [active, { ...HUB.download, state: "done" }],
  });
  await act(async () => {});
  const calls = (path: string) => request.mock.calls.filter(([p]) => p === path).length;
  const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
  await tick(1499);
  expect(calls(`${root}/downloads`)).toBe(0);
  await tick(1);
  expect(calls(`${root}/downloads`)).toBe(1);
  expect(calls(root)).toBe(1);
  await tick(1500);
  expect(calls(root)).toBe(2);
  await tick(6000);
  expect(calls(`${root}/downloads`)).toBe(2);
  expect(calls(root)).toBe(2);
});
