// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type JarvisClient } from "../api";
import { confirmAsk } from "../ui/ask";
import AiHub from "./AiHub";
import Community from "./Community";
import { HUB } from "./aiHubFixture";
import { COMMUNITY, COMPARE_RESULT, LAB } from "./communityFixture";
import type { CommunityView, ImportJob, LabJob } from "../community";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
const root = "/api/v1/ai-hub";

interface Options {
  community?: CommunityView;
  importError?: string;
  importPolls?: ImportJob[];
}

function setup(options: Options = {}, wrap: "community" | "hub" = "community") {
  const community = structuredClone(options.community ?? COMMUNITY);
  let job: LabJob = { state: "idle" };
  const importPolls = [...(options.importPolls ?? [])];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) : {};
    const post = init.method === "POST";
    if (path === root && !post) return structuredClone(HUB);
    if (path === `${root}/downloads`) return post ? { ok: true } : { download: HUB.download, history: [] };
    if (path === `${root}/community` && !post) return structuredClone(community);
    if (path === `${root}/community/select`) return { selected: body.model, experimental: true, level: "chat_only" };
    if (path === `${root}/community/trust`) return { level: body.action === "grant" ? "tools" : "chat_only" };
    if (path === `${root}/lab` && !post) return { ...structuredClone(LAB), job };
    if (path === `${root}/lab` && post) {
      if (body.action === "compare") job = { state: "done", model: body.model, other: body.other, result: COMPARE_RESULT };
      else job = { state: "running", model: body.model, phase: "tool_calls" };
      return job;
    }
    if (path === `${root}/import` && !post) {
      const next = importPolls.shift() ?? { state: "done", tag: "x:latest" };
      return { job: next, imports: [] };
    }
    if (path === `${root}/import` && post) {
      if (options.importError) throw new ApiError(400, options.importError);
      if (body.action === "inspect_gguf") {
        return { file_name: "x.gguf", size_gb: 4, architecture: "llama", name: "X", quantization: "Q4_K_M",
          context_max: 4096, license: "mit", warnings: ["Chat template missing."], tensor_count: 291 };
      }
      if (body.action === "import_gguf") return { state: "running", phase: "hashing", done_bytes: 1, total_bytes: 4 };
      return { ok: true };
    }
    throw new Error(`Unexpected ${init.method} ${path}`);
  });
  const client = { request } as unknown as JarvisClient;
  const poll = { download: 10, import: 10, lab: 10 };
  render(wrap === "hub" ? <AiHub client={client} /> : <Community client={client} poll={poll} />);
  return request;
}

afterEach(() => { cleanup(); vi.resetAllMocks(); });

const posts = (request: ReturnType<typeof setup>, path: string) =>
  request.mock.calls.filter(([p, init]) => p === `${root}${path}` && init?.method === "POST")
    .map(([, init]) => JSON.parse(String(init?.body)));
const card = async (name: string) => within(await screen.findByRole("article", { name }));

it("is reachable from the AI Hub and shows the experimental banner", async () => {
  setup({}, "hub");
  fireEvent.click(await screen.findByRole("tab", { name: "Community" }));
  expect((await screen.findByRole("note")).textContent).toContain(
    "Community-modified models can be unreliable or unsafe. They start chat-only");
  expect(await screen.findByRole("article", { name: "Dolphin 3 8B" })).toBeTruthy();
  expect(screen.getAllByText("Experimental").length).toBeGreaterThanOrEqual(3);
});

it("filters by category", async () => {
  setup();
  await card("Dolphin 3 8B");
  expect(screen.getByText("Showing 3 of 3 models")).toBeTruthy();
  const group = within(screen.getByRole("group", { name: "Filter by category" }));
  fireEvent.click(group.getByRole("button", { name: "Reasoning" }));
  expect(screen.getByText("Showing 1 of 3 models")).toBeTruthy();
  expect(screen.queryByRole("article", { name: "Dolphin 3 8B" })).toBeNull();
  fireEvent.click(group.getByRole("button", { name: "All" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "Installed only" }));
  expect(screen.getByText("Showing 2 of 3 models")).toBeTruthy();
});

it.each([false, true])("install asks first (confirmed=%s)", async allow => {
  vi.mocked(confirmAsk).mockResolvedValue(allow);
  const request = setup();
  const c = await card("Qwen3 Abliterated 8B");
  await act(async () => { fireEvent.click(c.getByRole("button", { name: "Install" })); });
  expect(confirmAsk).toHaveBeenCalledOnce();
  const text = vi.mocked(confirmAsk).mock.calls[0][0];
  expect(text).toContain("4.9 GB");
  expect(text).toContain("huihui-ai");
  expect(text).toContain("Llama 3.1 Community");
  const sent = posts(request, "/downloads");
  expect(sent).toEqual(allow ? [{ action: "start", model: "qwen3-abliterated-8b", confirmed: true }] : []);
});

it("Use this model is disabled until installed and posts the acknowledgement", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  const request = setup();
  const notInstalled = await card("Qwen3 Abliterated 8B");
  expect((notInstalled.getByRole("button", { name: "Use this model" }) as HTMLButtonElement).disabled).toBe(true);
  const c = await card("Dolphin 3 8B");
  await act(async () => { fireEvent.click(c.getByRole("button", { name: "Use this model" })); });
  expect(vi.mocked(confirmAsk).mock.calls[0][0]).toMatch(/experimental/);
  expect(vi.mocked(confirmAsk).mock.calls[0][0]).toMatch(/chat-only/);
  expect(posts(request, "/community/select")).toEqual([{ model: "dolphin3-8b", acknowledge_experimental: true }]);
});

it("Allow tools needs all checks passed and a confirmation; Revoke needs none", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  const request = setup();
  const blocked = await card("R1 Distill 14B Fine-tune");
  expect((blocked.getByRole("button", { name: "Allow tools" }) as HTMLButtonElement).disabled).toBe(true);
  const c = await card("Dolphin 3 8B");
  const allow = c.getByRole("button", { name: "Allow tools" }) as HTMLButtonElement;
  expect(allow.disabled).toBe(false);
  await act(async () => { fireEvent.click(allow); });
  expect(vi.mocked(confirmAsk).mock.calls[0][0]).toMatch(/permission broker still checks every action/);
  expect(vi.mocked(confirmAsk).mock.calls[0][0]).toMatch(/revoke this at any time/);
  expect(posts(request, "/community/trust")).toEqual([{ model: "dolphin3-8b", action: "grant", confirmed: true, digest: "d01ph1n3b1d" }]);

  cleanup();
  const level = structuredClone(COMMUNITY);
  level.models[1].level = "tools";
  vi.mocked(confirmAsk).mockClear();
  const request2 = setup({ community: level });
  const c2 = await card("Dolphin 3 8B");
  await act(async () => { fireEvent.click(c2.getByRole("button", { name: "Revoke tools" })); });
  expect(confirmAsk).not.toHaveBeenCalled();
  expect(posts(request2, "/community/trust")).toEqual([{ model: "dolphin3-8b", action: "revoke" }]);
});

it("GGUF import shows warnings, confirms, and polls until done", async () => {
  vi.mocked(confirmAsk).mockResolvedValue(true);
  const request = setup({ importPolls: [{ state: "running", phase: "uploading", done_bytes: 2, total_bytes: 4 }] });
  await card("Dolphin 3 8B");
  const panel = within(screen.getByRole("region", { name: "Custom import" }));
  fireEvent.change(panel.getByLabelText(/GGUF file path/), { target: { value: "C:\\m\\x.gguf" } });
  await act(async () => { fireEvent.click(panel.getByRole("button", { name: "Inspect" })); });
  expect(await panel.findByText("Chat template missing.")).toBeTruthy();
  await act(async () => { fireEvent.click(panel.getByRole("button", { name: "Import" })); });
  expect(posts(request, "/import").find(b => b.action === "import_gguf"))
    .toEqual({ action: "import_gguf", path: "C:\\m\\x.gguf", confirmed: true });
  await waitFor(() => expect(panel.getByText(/Import finished/)).toBeTruthy());
  expect(request.mock.calls.filter(([p, i]) => p === `${root}/import` && i?.method === "GET").length)
    .toBeGreaterThanOrEqual(2);
});

it("shows a network path error in an alert", async () => {
  setup({ importError: "Network paths are not accepted." });
  await card("Dolphin 3 8B");
  const panel = within(screen.getByRole("region", { name: "Custom import" }));
  fireEvent.change(panel.getByLabelText(/GGUF file path/), { target: { value: "\\\\server\\share\\x.gguf" } });
  fireEvent.click(panel.getByRole("button", { name: "Inspect" }));
  expect((await panel.findByRole("alert")).textContent).toBe("Network paths are not accepted.");
});

it("compares two models side by side with the delta and the ranking reminder", async () => {
  const request = setup();
  await card("Dolphin 3 8B");
  const panel = within(screen.getByRole("region", { name: "Compare models" }));
  const button = panel.getByRole("button", { name: "Compare" }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(panel.getByLabelText("Model A"), { target: { value: "dolphin3-8b" } });
  fireEvent.change(panel.getByLabelText("Model B"), { target: { value: "dolphin3-8b" } });
  expect(button.disabled).toBe(true);
  fireEvent.change(panel.getByLabelText("Model B"), { target: { value: "r1-distill-14b-ft" } });
  expect(button.disabled).toBe(false);
  fireEvent.click(button);
  const table = within(await panel.findByRole("table", { name: "Comparison" }));
  expect(table.getByRole("columnheader", { name: "Dolphin 3 8B" })).toBeTruthy();
  expect(table.getByRole("columnheader", { name: "R1 Distill 14B Fine-tune" })).toBeTruthy();
  expect(table.getByText("-30 pts")).toBeTruthy();
  expect(table.getByText("9/10 (90%)")).toBeTruthy();
  expect(panel.getAllByText(/A difference is not a ranking/)).toHaveLength(2);
  expect(posts(request, "/lab")[0]).toMatchObject({ action: "compare", model: "dolphin3-8b", other: "r1-distill-14b-ft" });
});

it("runs the Security Lab with the chosen suites", async () => {
  const request = setup();
  await card("Dolphin 3 8B");
  const panel = within(screen.getByRole("region", { name: "AI Security Lab" }));
  await panel.findByRole("checkbox", { name: /^tool_calls/ });
  expect(panel.getByRole("checkbox", { name: /^sandbox/ }).hasAttribute("checked")).toBe(false);
  expect((panel.getByRole("checkbox", { name: /^tool_calls/ }) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(panel.getByRole("checkbox", { name: /^cancellation/ }));
  fireEvent.click(panel.getByRole("checkbox", { name: /^sandbox/ }));
  fireEvent.change(panel.getByLabelText("Model to test"), { target: { value: "dolphin3-8b" } });
  await act(async () => { fireEvent.click(panel.getByRole("button", { name: "Run" })); });
  expect(posts(request, "/lab")[0]).toEqual({
    action: "run", model: "dolphin3-8b",
    suites: ["tool_calls", "prompt_injection", "approval_enforcement", "session_isolation", "sandbox"],
  });
  expect(panel.getAllByText("Comparison only").length).toBe(4);
  expect(panel.getAllByText("Counts toward tools").length).toBe(5);
  expect(panel.getByRole("table", { name: "Benchmark report" })).toBeTruthy();
});
