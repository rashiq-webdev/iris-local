// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { ChatStreamEvent, TurnResult } from "../types";
import Chat from "./Chat";

afterEach(cleanup);

it("shows the live draft, clears it on reset, and replaces it with the stopped reply", async () => {
  const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "scrollIntoView");
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  try {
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
  } finally {
    if (original) Object.defineProperty(HTMLElement.prototype, "scrollIntoView", original);
    else Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
  }
});
