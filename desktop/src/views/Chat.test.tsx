// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { ChatStreamEvent, TurnResult } from "../types";
import Chat from "./Chat";
import { BRAND } from "../branding";

const originalScroll = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollIntoView");

beforeEach(() => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  window.sessionStorage.clear();
  if (originalScroll) Object.defineProperty(HTMLElement.prototype, "scrollIntoView", originalScroll);
  else Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
});

it("shows the live draft, clears it on reset, and replaces it with the stopped reply", async () => {
  let emit: (event: ChatStreamEvent) => void = () => {};
  let finish: (result: TurnResult) => void = () => {};
  const chatStream = vi.fn((_text, _options, onEvent: typeof emit) => {
    emit = onEvent;
    return new Promise<TurnResult>((resolve) => {
      finish = resolve;
    });
  });
  const stopChat = vi.fn(async () => ({ ok: true, stopped: true }));
  const client = { chatStream, stopChat } as unknown as JarvisClient;
  render(<Chat client={client} status={null} />);
  fireEvent.change(screen.getByPlaceholderText(`Message ${BRAND.assistant}`), { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  act(() => emit({ type: "text", text: "First draft" }));
  expect(screen.getByText("First draft").getAttribute("aria-live")).toBe("polite");
  act(() => emit({ type: "reset" }));
  expect(screen.queryByText("First draft")).toBeNull();
  act(() => emit({ type: "text", text: "Second draft" }));

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  });
  expect(stopChat).toHaveBeenCalledTimes(1);
  await act(async () => {
    finish({ reply: "Stopped." });
  });
  expect(screen.getByText("Stopped.")).toBeTruthy();
  expect(screen.queryByText("Second draft")).toBeNull();
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
});

it.each([
  { brain: { brain: "local", model: "qwen3.5:9b" }, name: "qwen3.5:9b" },
  { brain: { brain: "deep", label: "Deep: Colibri" }, name: "Deep: Colibri" },
  { brain: { brain: "claude", label: "Claude" }, name: "Claude" },
  { brain: { brain: "local" }, name: "Local" },
  { brain: undefined, name: null },
])("shows the reported brain name in the reply footer ($name)", async ({ brain, name }) => {
  const chatStream = vi.fn(async () => ({ reply: "Answer.", brain }));
  const client = { chatStream } as unknown as JarvisClient;
  render(<Chat client={client} status={null} />);
  fireEvent.change(screen.getByPlaceholderText(`Message ${BRAND.assistant}`), { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  const answer = await screen.findByText("Answer.");
  expect(answer.closest(".bubble")?.querySelector(".meta")?.textContent ?? null).toBe(name);
});

it("keeps Deep selected across Chat remounts", async () => {
  const chatStream = vi.fn(async () => ({ reply: "Answer." }));
  const deepBrain = vi.fn(async () => ({ running: true }));
  const client = { chatStream, deepBrain } as unknown as JarvisClient;
  const { unmount } = render(<Chat client={client} status={null} />);
  const toggle = screen.getByRole("button", { name: "Deep" });
  await waitFor(() => expect((toggle as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(toggle);
  unmount();

  render(<Chat client={client} status={null} />);
  expect(screen.getByRole("button", { name: "Deep" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.change(screen.getByPlaceholderText(`Message ${BRAND.assistant}`), { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(chatStream).toHaveBeenCalledWith("Hello", { speak: false, lang: "en", brain: "deep", chatId: expect.stringMatching(/^[0-9a-f]{16}$/) }, expect.any(Function));
  expect((await screen.findByText("Answer.")).closest(".bubble")?.querySelector(".meta")).toBeNull();
});

it(`lists kept chats, opens one into the transcript and makes ${BRAND.assistant} remember it before the next message`, async () => {
  const chatSessions = vi.fn(async () => ({ enabled: true, sessions: [
    { id: "aaaabbbbccccdddd", title: "Plan the trip", updated: "2026-12-05T10:00:00+05:30", created: "2026-12-05T09:00:00+05:30", count: 2, channel: "desktop" },
    { id: "eeeeffffgggghhhh", title: "Fix the printer", updated: "2026-12-04T10:00:00+05:30", created: "2026-12-04T09:00:00+05:30", count: 4, channel: "phone" },
  ] }));
  const chatSession = vi.fn(async (id: string) => ({
    id, title: "Plan the trip", updated: "", created: "", count: 2, channel: "desktop",
    messages: [{ from: "you", text: "Where should we go?", time: "" }, { from: "jarvis", text: "Goa in winter.", time: "", brain: "Local" }],
  }));
  const calls: string[] = [];
  const resumeChat = vi.fn(async () => { calls.push("resume"); return { ok: true, remembered: 1 }; });
  const chatStream = vi.fn(async (_text: string, options: { chatId?: string }) => { calls.push("send:" + options.chatId); return { reply: "Sure." }; });
  const client = { chatSessions, chatSession, resumeChat, chatStream } as unknown as JarvisClient;
  render(<Chat client={client} status={null} />);

  fireEvent.click(screen.getByRole("button", { name: "History" }));
  await waitFor(() => expect(screen.getByText("Plan the trip")).toBeTruthy());
  fireEvent.change(screen.getByLabelText("Search chats"), { target: { value: "printer" } });
  expect(screen.queryByText("Plan the trip")).toBeNull();
  fireEvent.change(screen.getByLabelText("Search chats"), { target: { value: "" } });

  await act(async () => { fireEvent.click(screen.getByText("Plan the trip")); });
  await waitFor(() => expect(screen.getByText("Goa in winter.")).toBeTruthy());
  expect(screen.getByText("Where should we go?")).toBeTruthy();
  expect(resumeChat).not.toHaveBeenCalled(); // only when the next message is sent

  fireEvent.change(screen.getByPlaceholderText(`Message ${BRAND.assistant}`), { target: { value: "and the budget?" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
  expect(calls).toEqual(["resume", "send:aaaabbbbccccdddd"]); // same chat id, memory first
});

it("starts a new chat with a fresh id and an empty transcript", async () => {
  const ids: Array<string | undefined> = [];
  const chatStream = vi.fn(async (_text: string, options: { chatId?: string }) => { ids.push(options.chatId); return { reply: "ok" }; });
  const client = { chatStream } as unknown as JarvisClient;
  render(<Chat client={client} status={null} />);
  for (const word of ["one", "two"]) {
    fireEvent.change(screen.getByPlaceholderText(`Message ${BRAND.assistant}`), { target: { value: word } });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Send" })); });
    if (word === "one") fireEvent.click(screen.getByRole("button", { name: "New chat" }));
  }
  expect(screen.queryByText("one")).toBeNull();
  expect(ids[0]).toMatch(/^[0-9a-f]{16}$/);
  expect(ids[1]).toMatch(/^[0-9a-f]{16}$/);
  expect(ids[0]).not.toBe(ids[1]);
});

it("deleting needs a second click, and says when history is off", async () => {
  let enabled = true;
  const chatSessions = vi.fn(async () => ({ enabled, sessions: enabled ? [
    { id: "aaaabbbbccccdddd", title: "Old chat", updated: "", created: "", count: 2, channel: "desktop" }] : [] }));
  const deleteChat = vi.fn(async () => ({ ok: true, deleted: 1 }));
  const deleteAllChats = vi.fn(async () => ({ ok: true, deleted: 1 }));
  const client = { chatSessions, deleteChat, deleteAllChats } as unknown as JarvisClient;
  render(<Chat client={client} status={null} />);
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  await waitFor(() => expect(screen.getByText("Old chat")).toBeTruthy());
  fireEvent.click(screen.getByRole("button", { name: "Delete chat Old chat" }));
  expect(deleteChat).not.toHaveBeenCalled();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Delete chat Old chat" })); });
  expect(deleteChat).toHaveBeenCalledWith("aaaabbbbccccdddd");
  fireEvent.click(screen.getByRole("button", { name: "Delete all chats" }));
  expect(deleteAllChats).not.toHaveBeenCalled();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Really delete ALL chats?" })); });
  expect(deleteAllChats).toHaveBeenCalledTimes(1);
  enabled = false;
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  fireEvent.click(screen.getByRole("button", { name: "History" }));
  await waitFor(() => expect(screen.getByText(/switched off/)).toBeTruthy());
});
