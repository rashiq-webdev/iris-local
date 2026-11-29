// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { ChatStreamEvent, TurnResult } from "../types";
import Chat from "./Chat";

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
  fireEvent.change(screen.getByPlaceholderText("Message Jarvis"), { target: { value: "Hello" } });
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
  fireEvent.change(screen.getByPlaceholderText("Message Jarvis"), { target: { value: "Hello" } });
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
  fireEvent.change(screen.getByPlaceholderText("Message Jarvis"), { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(chatStream).toHaveBeenCalledWith("Hello", { speak: false, lang: "en", brain: "deep" }, expect.any(Function));
  expect((await screen.findByText("Answer.")).closest(".bubble")?.querySelector(".meta")).toBeNull();
});
