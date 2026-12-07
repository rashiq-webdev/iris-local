// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type JarvisClient } from "../api";
import type { BenchRun, Download, HubView } from "../aiHub";
import { confirmAsk } from "../ui/ask";
import AiHub from "./AiHub";
import { HUB } from "./aiHubFixture";
import { BRAND } from "../branding";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
const root = "/api/v1/ai-hub";

function setup(options: {
  initial?: HubView;
  polls?: Download[];
  postError?: string;
  benchmarkError?: string;
  benchmark?: Promise<BenchRun>;
} = {}) {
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
    if (path === `${root}/models/delete` && init.method === "POST") return { ok: true };
    if (path === `${root}/benchmark` && init.method === "POST") {
      if (options.benchmarkError) throw new ApiError(502, options.benchmarkError);
      const result = await options.benchmark;
      if (!result?.model) throw new Error("Missing benchmark response in test.");
      const { model, tools_verified, ...benchmark } = result;
      view = {
        ...view,
        benchmarks: { ...view.benchmarks, [model]: benchmark },
        models: view.models.map(m => m.id === model
          ? { ...m, benchmark, tools_verified: tools_verified === true }
          : m),
      };
      return result;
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
  expect(remove.title).toBe(`In use by ${BRAND.assistant}`);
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

function detail(name = "Qwen3.5 9B") {
  fireEvent.click(screen.getByRole("button", { name: new RegExp(`^${name}$`) }));
  return within(screen.getByRole("complementary", { name }));
}

function testButton(panel: ReturnType<typeof within>) {
  return panel.getByRole("button", { name: "Test on this PC" }) as HTMLButtonElement;
}

it("shows the 9B measurements, date and verified tool calling", async () => {
  setup();
  await explore();
  const panel = detail();
  expect(panel.getByRole("heading", { name: "Measured on this PC" })).toBeTruthy();
  for (const value of ["0.09 s", "81 tokens/s", "2.2 GB", "10.1 s", "Verified", "routing 2/2"]) {
    expect(panel.getByText(value)).toBeTruthy();
  }
  expect(panel.getByText(new Date("2026-12-02T13:10:07+00:00").toLocaleDateString()).tagName).toBe("TIME");
  expect(screen.getAllByText("Tools verified")).toHaveLength(1);
});

it("shows the old 2B test without treating its passing result as verified", async () => {
  setup();
  await explore();
  const panel = detail("Qwen3.5 2B");
  expect(panel.getByText("Not verified")).toBeTruthy();
  expect(panel.getByText(/older, easier test: run it again/)).toBeTruthy();
});

it("shows Not tested for an installed catalog model without a result", async () => {
  const initial = structuredClone(HUB);
  initial.models.find(m => m.id === "qwen3.5-4b")!.installed = true;
  setup({ initial });
  await explore();
  expect(detail("Qwen3.5 4B").getByText("Not tested")).toBeTruthy();
});

it("shows the Tools chips and compact speed in the Installed table", async () => {
  setup({ initial: {
    ...HUB, other_installed: [{ tag: "custom:latest", size_gb: 1 }],  // the real server shape: `tag`, not `name`
  } });
  fireEvent.click(await screen.findByRole("tab", { name: /^Installed/ }));
  expect(screen.getByRole("columnheader", { name: "Tools" })).toBeTruthy();
  const row = (name: RegExp) => within(screen.getByRole("row", { name }));
  expect(row(/Qwen3\.5 9B/).getByText("Verified")).toBeTruthy();
  expect(row(/Qwen3\.5 9B/).getByText("81 tok/s")).toBeTruthy();
  expect(row(/Qwen3\.5 2B/).getByText("Not verified")).toBeTruthy();
  expect(row(/custom:latest/).getByText("Not tested")).toBeTruthy();
});

it(`deletes a model that is not in ${BRAND.assistant}'s catalog by the tag the server sends`, async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  const request = setup({ initial: { ...HUB, other_installed: [{ tag: "custom:latest", size_gb: 1 }] } });
  fireEvent.click(await screen.findByRole("tab", { name: /^Installed/ }));
  fireEvent.click(screen.getByRole("button", { name: "Delete custom:latest" }));
  await waitFor(() => expect(request).toHaveBeenCalledWith(`${root}/models/delete`, expect.objectContaining({
    method: "POST", body: JSON.stringify({ model: "custom:latest", confirmed: true }),
  })));
  expect(screen.queryByText("Choose a model.")).toBeNull();
});

it("confirms the benchmark, posts once, shows progress and refetches on success", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  let finish!: (value: BenchRun) => void;
  const benchmark = new Promise<BenchRun>(resolve => { finish = resolve; });
  const request = setup({ benchmark });
  await explore();
  const panel = detail();
  fireEvent.click(testButton(panel));
  expect(confirmAsk).toHaveBeenCalledWith(
    "Loads the model and runs about 15 short checks (about a minute). " +
    `It may briefly unload the model ${BRAND.assistant} is using. Nothing is changed on your PC.`,
    { title: "Test Qwen3.5 9B on this PC?", action: "Run test" },
  );
  expect((await panel.findByRole("status")).textContent).toBe("Testing… this takes about a minute");
  expect(testButton(panel).disabled).toBe(true);
  expect(testButton(detail("Qwen3.5 2B")).disabled).toBe(true);
  detail();
  const posts = request.mock.calls.filter(([, init]) => init?.method === "POST");
  expect(posts).toHaveLength(1);
  expect(posts[0][0]).toBe(`${root}/benchmark`);
  expect(JSON.parse(String(posts[0][1]?.body))).toEqual({ model: "qwen3.5-9b", confirmed: true });
  expect(request.mock.calls.filter(([path]) => path === root)).toHaveLength(1);

  await act(async () => {
    finish({ model: "qwen3.5-9b", bench: { tokens_per_s: 94.7 }, tools_verified: true });
  });
  expect(request.mock.calls.filter(([path]) => path === root)).toHaveLength(2);
  expect(panel.getByText("95 tokens/s")).toBeTruthy();
  expect(panel.queryByRole("status")).toBeNull();
  expect(testButton(panel).disabled).toBe(false);
});

it("does not post a benchmark when confirmation is declined", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(false);
  const request = setup();
  await explore();
  const panel = detail();
  await act(async () => { fireEvent.click(testButton(panel)); });
  expect(confirmAsk).toHaveBeenCalledOnce();
  expect(request.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
  expect(panel.queryByRole("status")).toBeNull();
  expect(testButton(panel).disabled).toBe(false);
});

it("shows the benchmark API error beneath the test button", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  setup({ benchmarkError: "The model could not be loaded." });
  await explore();
  const panel = detail();
  fireEvent.click(testButton(panel));
  const error = await panel.findByRole("alert");
  expect(error.textContent).toBe("The model could not be loaded.");
  expect(error.previousElementSibling).toBe(testButton(panel));
  expect(testButton(panel).disabled).toBe(false);
});

it("disables the test button while a download runs", async () => {
  const request = setup({
    initial: { ...HUB, download: { ...HUB.download, running: true, state: "running" } },
  });
  await explore();
  const button = testButton(detail());
  expect(button.disabled).toBe(true);
  fireEvent.click(button);
  expect(confirmAsk).not.toHaveBeenCalled();
  expect(request.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
});

it("omits missing, null and non-finite measurements and check counts", async () => {
  const initial = structuredClone(HUB);
  const model = initial.models.find(m => m.id === "qwen3.5-9b")!;
  model.tools_verified = false;
  model.benchmark = {
    bench: { first_token_s: null, tokens_per_s: NaN, cold_load_s: Infinity, ram_gb: 0 },
    tool_test: { version: 2, by_category: { routing: [null, 2] } },
  };
  setup({ initial });
  await explore();
  const panel = detail();
  for (const label of ["First reply", "Speed", "Graphics memory", "Cold load", "RAM"]) {
    expect(panel.queryByText(label, { exact: true })).toBeNull();
  }
  expect(panel.queryByText(/NaN|Infinity|tokens\/s|routing/)).toBeNull();
});

it("explains failures and an installed digest change without granting verification", async () => {
  const initial = structuredClone(HUB);
  const model = initial.models.find(m => m.id === "qwen3.5-9b")!;
  model.tools_verified = false;
  model.benchmark = {
    digest: "old-digest",
    bench: { vram_gb: 2, ram_gb: 1.5 },
    tool_test: {
      passes: 9, total: 12, passed: false, version: 2,
      by_category: { language: [1, 2] },
      cases: [{ case: "volume", passed: false, reason: "level should be 30" }],
    },
  };
  setup({ initial });
  await explore();
  const panel = detail();
  expect(panel.getByText("Not verified")).toBeTruthy();
  expect(panel.getByText("2.0 GB + 1.5 GB RAM")).toBeTruthy();
  expect(panel.getByText("Failed 3 of 12 checks.")).toBeTruthy();
  expect(panel.getByText("The model changed since the test.")).toBeTruthy();
  expect(panel.getByText("language 1/2").getAttribute("data-tone")).toBe("warn");
  expect(panel.getByText("volume")).toBeTruthy();
  expect(panel.getByText(/level should be 30/)).toBeTruthy();
});

it("opens the inner tab Help asked for and follows a later request", async () => {
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    if (path === root && init.method === "GET") return structuredClone(HUB);
    return { download: structuredClone(HUB.download), history: [] };
  });
  const client = { request } as unknown as JarvisClient;
  const view = render(<AiHub client={client} requestedTab={{ tab: "installed", nonce: 1 }} />);
  await waitFor(() => expect(screen.getByRole("tab", { name: /^Installed/ }).getAttribute("aria-selected")).toBe("true"));
  view.rerender(<AiHub client={client} requestedTab={{ tab: "made-up", nonce: 2 }} />);
  expect(screen.getByRole("tab", { name: /^Installed/ }).getAttribute("aria-selected")).toBe("true");
  view.rerender(<AiHub client={client} requestedTab={{ tab: "downloads", nonce: 3 }} />);
  await waitFor(() => expect(screen.getByRole("tab", { name: /^Downloads/ }).getAttribute("aria-selected")).toBe("true"));
});
