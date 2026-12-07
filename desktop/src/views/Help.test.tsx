// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { HelpClient } from "../helpApi";
import Help from "./Help";

const HIT = { id: "con.pair-phone", title: "Pair your phone", category: "connecting", summary: "Scan the code.", experimental: false,
  language_shown: "en", tamil_fallback: false, tamil_reviewed: false };
const ARTICLE = { ...HIT, difficulty: "beginner", summary: "Scan the code.", body: "Longer explanation.", steps: ["Open My devices.", "Scan."],
  troubleshooting: ["Check Wi-Fi."], flow_id: "pairing_failed", error_codes: ["HTTP_401"], last_verified_commit: "abc1234", language_shown: "en",
  tamil_fallback: false, tamil_reviewed: false, related: [{ ...HIT, id: "con.other", title: "Other article" }],
  nav_actions: [{ action: "desktop.open_devices", params: { tab: "pair" }, target: { screen: "devices", tab: "pair" }, label: "Open My devices" },
                { action: "desktop.open_section", params: { section: "made-up" }, target: { screen: "made-up" }, label: "Open nowhere" }] };

function setup() {
  const calls: { path: string; body?: Record<string, unknown> }[] = [];
  const request = vi.fn(async (path: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path, body });
    if (path.startsWith("/api/v1/help/categories")) {
      return { categories: [{ id: "connecting", label: path.includes("lang=ta") ? "இணைத்தல்" : "Connecting devices", label_en: "", label_ta: "", count: 1 }], kb_version: "1", counts: { articles: 1, tamil: 0 } };
    }
    if (path.startsWith("/api/v1/help/search")) return { results: [HIT] };
    if (path.startsWith("/api/v1/help/article/")) return path.includes("lang=ta") ? { ...ARTICLE, title: "தமிழ் தலைப்பு", notice: "tamil_not_reviewed" } : { ...ARTICLE, title: "Pair your phone" };
    if (path.startsWith("/api/v1/help/faq")) return { faq: [{ id: "con.pair-phone", category: "connecting", question: "How do I pair?", answer: "Scan.", language_shown: "en", tamil_fallback: path.includes("lang=ta"), tamil_reviewed: false, experimental: false }] };
    if (path.startsWith("/api/v1/help/flows")) return { flows: [{ id: "pairing_failed", title: "Pairing failed", article_id: "con.pair-phone" }] };
    if (path === "/api/v1/help/diagnostics/preview") return { snapshot: { free_memory_gb: 8 }, rows: [{ field: "free_memory_gb", value: "8" }], note: "Nothing leaves this PC." };
    if (path === "/api/v1/help/troubleshoot/run") return { flow_id: "pairing_failed", title: "Pairing failed", outcome: "problem_found", steps: [{ id: "s1", question: "Is the PC reachable?", status: "problem", explanation: "It is not." }],
      next_actions: [{ type: "navigate", action: "desktop.open_devices", params: { tab: "pair" } }, { type: "instruction", text: "Restart the app." }], article_id: "con.pair-phone", notes: [] };
    if (path === "/api/v1/help/feedback") return { ok: true };
    throw new Error(`Unexpected ${path}`);
  });
  const onNavigate = vi.fn();
  render(<Help client={{ request } as unknown as HelpClient} onNavigate={onNavigate} />);
  return { calls, onNavigate };
}

beforeEach(() => window.localStorage.clear());
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("lists categories and articles, and searches as the user types", async () => {
  const { calls } = setup();
  expect(await screen.findByRole("button", { name: "Connecting devices" })).toBeTruthy();
  expect(await screen.findByText("Scan the code.")).toBeTruthy();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "phone cannot connect" } });
  await waitFor(() => expect(calls.some((c) => c.path.includes("q=phone%20cannot%20connect"))).toBe(true));
  expect(screen.getByText("Offline: help works without internet or an AI model")).toBeTruthy();
});

it("opens an article with only verified, known-screen buttons, and simple mode hides the long text", async () => {
  const { onNavigate } = setup();
  fireEvent.click(await screen.findByRole("button", { name: /Pair your phone/ }));
  expect(await screen.findByRole("heading", { name: "Pair your phone", level: 2 })).toBeTruthy();
  expect(screen.getByText("Open My devices.")).toBeTruthy();
  expect(screen.queryByText("Longer explanation.")).toBeNull();
  expect(screen.queryByRole("button", { name: "Open nowhere" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open My devices" }));
  expect(onNavigate).toHaveBeenCalledWith("devices", "pair");
  fireEvent.click(screen.getByRole("button", { name: "Advanced" }));
  expect(screen.getByText("Longer explanation.")).toBeTruthy();
  expect(screen.getByText("HTTP_401")).toBeTruthy();
});

it("switches to Tamil, shows the review notice and remembers the choice", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: /Pair your phone/ }));
  await screen.findByRole("heading", { name: "Pair your phone", level: 2 });
  fireEvent.click(screen.getByRole("button", { name: "தமிழ்" }));
  expect(await screen.findByRole("heading", { name: "தமிழ் தலைப்பு", level: 2 })).toBeTruthy();
  expect(screen.getAllByText(/தாய்மொழிப் பேச்சாளர்/).length).toBeGreaterThanOrEqual(2); // article note and the interface notice
  expect(screen.getByTestId("tamil-ui-notice")).toBeTruthy();
  expect(window.localStorage.getItem("help.lang")).toBe('"ta"');
  expect(screen.getByText("உதவி மையம்")).toBeTruthy();
});

it("FAQ tab lists questions and says when Tamil is missing", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "தமிழ்" }));
  fireEvent.click(screen.getByRole("tab", { name: "அடிக்கடி கேட்கப்படும் கேள்விகள்" }));
  expect(await screen.findByText("How do I pair?")).toBeTruthy();
  expect(screen.getByText("தமிழ் பதிப்பு இன்னும் இல்லை; ஆங்கிலம் காட்டப்படுகிறது.")).toBeTruthy();
});

it("saves an article and lists it under recent and saved", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: /Pair your phone/ }));
  await screen.findByRole("heading", { name: "Pair your phone", level: 2 });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  const side = screen.getByRole("complementary", { name: "Your help" });
  expect(within(side).getAllByText("Pair your phone").length).toBe(2);
  expect(JSON.parse(window.localStorage.getItem("help.saved") ?? "[]")[0].id).toBe("con.pair-phone");
});

it("reads no PC status until the click, previews it first, then runs the guide on the previewed values", async () => {
  const { calls, onNavigate } = setup();
  fireEvent.click(await screen.findByRole("tab", { name: "Guided troubleshooting" }));
  fireEvent.click(await screen.findByRole("button", { name: "Pairing failed" }));
  expect(calls.some((c) => c.path.includes("diagnostics"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Read PC status (read-only)" }));
  expect(await screen.findByText("free_memory_gb")).toBeTruthy();
  expect(calls.some((c) => c.path.includes("troubleshoot/run"))).toBe(false);  // preview shown, nothing run yet
  expect(calls.find((c) => c.path.includes("diagnostics"))?.body).toEqual({ confirmed: true });
  fireEvent.click(screen.getByRole("button", { name: "Run the checks with these values" }));
  expect(await screen.findByText("It is not.")).toBeTruthy();
  expect(calls.find((c) => c.path.includes("troubleshoot/run"))?.body).toEqual({ flow_id: "pairing_failed", snapshot: { free_memory_gb: 8 } });
  expect(screen.getByText("Restart the app.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open My devices" }));
  expect(onNavigate).toHaveBeenCalledWith("devices", "pair");
});

it("cancelling the preview shares and runs nothing", async () => {
  const { calls } = setup();
  fireEvent.click(await screen.findByRole("tab", { name: "Guided troubleshooting" }));
  fireEvent.click(await screen.findByRole("button", { name: "Pairing failed" }));
  fireEvent.click(screen.getByRole("button", { name: "Read PC status (read-only)" }));
  await screen.findByText("free_memory_gb");
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByText("free_memory_gb")).toBeNull();
  expect(calls.some((c) => c.path.includes("troubleshoot/run"))).toBe(false);
});

it("reports incorrect help with a note saved through the local feedback route", async () => {
  const { calls } = setup();
  fireEvent.click(await screen.findByRole("button", { name: /Pair your phone/ }));
  await screen.findByRole("heading", { name: "Pair your phone", level: 2 });
  fireEvent.click(screen.getByRole("button", { name: "Report incorrect help" }));
  fireEvent.change(screen.getByLabelText("What is wrong or missing?"), { target: { value: "Step 2 is wrong" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
  await waitFor(() => expect(calls.find((c) => c.path === "/api/v1/help/feedback")?.body).toEqual({ kind: "incorrect", article_id: "con.pair-phone", note: "Step 2 is wrong", lang: "en" }));
  expect(await screen.findByText(/Saved on this PC only/)).toBeTruthy();
});
