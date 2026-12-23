// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { CompanionDevice, CompanionOverview } from "../companionApi";
import Companion from "./Companion";

const asked = vi.hoisted(() => ({ answer: true, messages: [] as string[] }));
vi.mock("../ui/ask", () => ({
  confirmAsk: vi.fn(async (message: string) => { asked.messages.push(message); return asked.answer; }),
  promptAsk: vi.fn(async () => null),
}));

const briefing = { enabled: false, time: "08:00", sections: ["tasks"] };
const phone: CompanionDevice = {
  id: "dev1", name: "Pixel 8", type: "phone", online: true, paired: true, grants: ["assistant"], memory_count: 2, stored: true,
  rules: [{ id: "ab12cd34", name: "Battery low", metric: "pc_battery_percent", op: "below", threshold: 20, enabled: true }],
  prefs: {
    preferred_name: "Rashi", language: "en", update_categories: ["development"], notification_frequency: "digest",
    authorized_sources: ["tasks"],
    briefings: { morning: { ...briefing }, evening: { ...briefing, time: "19:00" }, custom: [], speak: false, polish: false },
  },
};
const vocabulary = {
  update_categories: ["development", "tasks", "pc_health"], sections: ["tasks", "pc"], frequencies: ["instant", "digest"],
  metrics: { pc_battery_percent: { label: "PC battery", unit: "%", ops: ["below", "above"], min: 1, max: 99 } }, pc_may_set: [],
};

interface Calls { path: string; body?: Record<string, unknown> }

function setup(overview: Partial<CompanionOverview> = {}) {
  const calls: Calls[] = [];
  const request = vi.fn(async (path: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ path, body });
    if (path === "/api/v1/companion/personal/overview") return { enabled: true, devices: [phone], vocabulary, ...overview };
    if (path.startsWith("/api/v1/companion/personal/history?")) return { supported: true, events: [{ title: "Morning briefing", private: true, time: "10:00" }] };
    if (path === "/api/v1/companion/personal/feature") return { enabled: body?.on };
    return { ok: true, supported: true };
  });
  render(<Companion client={{ request } as unknown as JarvisClient} />);
  return { calls };
}

describe("Companion view", () => {
  beforeEach(() => { asked.answer = true; asked.messages = []; });
  afterEach(() => cleanup());

  it("is off by default and says the phone owns overlay, microphone and notification permissions", async () => {
    setup({ enabled: false, devices: [] });
    expect((await screen.findByRole("switch", { name: "Companion feature" }) as HTMLInputElement).checked).toBe(false);
    expect(screen.getByText(/overlay, microphone and notification permissions/i)).toBeTruthy();
    expect(await screen.findByText(/No phone is paired yet/)).toBeTruthy();   // the switch is there before the data is
  });

  it("turns the feature on from the PC", async () => {
    const { calls } = setup({ enabled: false });
    const toggle = await screen.findByRole("switch", { name: "Companion feature" }) as HTMLInputElement;
    await waitFor(() => expect(toggle.disabled).toBe(false));   // it cannot be used until the data has loaded
    fireEvent.click(toggle);
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/personal/feature") && call.body?.on === true)).toBe(true));
  });

  it("disables editing while the feature is off", async () => {
    setup({ enabled: false });
    expect((await screen.findByRole("checkbox", { name: "Tasks" }) as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Save for this phone" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("lists the paired phone with its preferences and saves only the fields the PC may set", async () => {
    const { calls } = setup();
    const card = await screen.findByRole("region", { name: "Pixel 8" });
    expect((within(card).getByRole("checkbox", { name: "Developer progress" }) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(card).getByRole("checkbox", { name: "PC health alerts" }));
    fireEvent.click(within(card).getByRole("checkbox", { name: "Morning briefing" }));
    fireEvent.change(within(card).getByLabelText("Notification frequency"), { target: { value: "instant" } });
    fireEvent.click(within(card).getByRole("button", { name: "Save for this phone" }));
    await waitFor(() => expect(calls.some((call) => call.path === "/api/v1/companion/prefs")).toBe(true));
    const saved = calls.find((call) => call.path === "/api/v1/companion/prefs")!.body!;
    expect(saved.device).toBe("dev1");
    expect(Object.keys(saved.prefs as object).sort()).toEqual(["briefings", "notification_frequency", "update_categories"]);
    expect((saved.prefs as { update_categories: string[] }).update_categories).toEqual(["development", "pc_health"]);
    expect((saved.prefs as { briefings: { morning: { enabled: boolean } } }).briefings.morning.enabled).toBe(true);
    expect(Object.keys((saved.prefs as { briefings: object }).briefings)).toEqual(["morning", "evening"]);  // never speak/polish
  });

  it("adds and removes monitoring tasks", async () => {
    const { calls } = setup();
    const card = await screen.findByRole("region", { name: "Pixel 8" });
    fireEvent.change(within(card).getByLabelText("Threshold"), { target: { value: "15" } });
    fireEvent.click(within(card).getByRole("button", { name: "Add monitoring task" }));
    await waitFor(() => expect(calls.some((call) => call.body?.action === "add")).toBe(true));
    expect(calls.find((call) => call.body?.action === "add")!.body).toEqual({
      device: "dev1", action: "add", rule: { metric: "pc_battery_percent", op: "below", threshold: 15 },
    });
    fireEvent.click(within(card).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls.some((call) => call.body?.action === "remove")).toBe(true));
    expect(calls.find((call) => call.body?.action === "remove")!.body).toMatchObject({ id: "ab12cd34" });
  });

  it("shows and clears the notification history", async () => {
    const { calls } = setup();
    const card = await screen.findByRole("region", { name: "Pixel 8" });
    fireEvent.click(within(card).getByRole("button", { name: "Show history" }));
    expect(await within(card).findByText(/Morning briefing/)).toBeTruthy();
    expect(within(card).getByText(/\(private\)/)).toBeTruthy();  // private bodies are not shown
    await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Clear history" })); });
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/history/clear"))).toBe(true));
  });

  it("asks before deleting memory and sends the confirmation the server requires", async () => {
    const { calls } = setup();
    const card = await screen.findByRole("region", { name: "Pixel 8" });
    asked.answer = false;
    await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Clear memory" })); });
    expect(calls.some((call) => call.path.endsWith("/memory/delete"))).toBe(false);
    asked.answer = true;
    await act(async () => { fireEvent.click(within(card).getByRole("button", { name: "Delete everything" })); });
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/memory/delete"))).toBe(true));
    expect(calls.find((call) => call.path.endsWith("/memory/delete"))!.body).toEqual({ device: "dev1", everything: true, confirmed: true });
  });

  it("marks a removed phone's leftover data and still allows deleting it", async () => {
    setup({ devices: [{ ...phone, id: "gone", name: "Removed device", paired: false, online: false }] });
    const card = await screen.findByRole("region", { name: "Removed device" });
    expect(within(card).getByText(/removed device \(data left on this PC\)/)).toBeTruthy();
    expect((within(card).getByRole("button", { name: "Delete everything" }) as HTMLButtonElement).disabled).toBe(false);
    expect((within(card).getByRole("button", { name: "Save for this phone" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
