// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { ChatStreamEvent, Status, TurnResult } from "../types";
import Compact from "./Compact";
import { BRAND } from "../branding";

afterEach(cleanup);

function mockSession() {
  let updateStatus: (status: Status) => void = () => {};
  const health = vi.fn(async () => ({}));
  const signIn = vi.fn(async () => {});
  const events = vi.fn((onStatus: typeof updateStatus) => {
    updateStatus = onStatus;
    return () => {};
  });
  return {
    health,
    signIn,
    events,
    emitStatus: (status: Status) => updateStatus(status),
  };
}

it("renders Quick ask, streams a reply and stops the current turn", async () => {
  let emit: (event: ChatStreamEvent) => void = () => {};
  let finish: (result: TurnResult) => void = () => {};
  const chatStream = vi.fn((_text, _options, onEvent: typeof emit) => {
    emit = onEvent;
    return new Promise<TurnResult>((resolve) => {
      finish = resolve;
    });
  });
  const stopChat = vi.fn(async () => ({ ok: true, stopped: true }));
  const session = mockSession();
  const client = { ...session, chatStream, stopChat } as unknown as JarvisClient;
  render(<Compact client={client} />);
  expect(screen.getByRole("heading", { name: "Quick ask" })).toBeTruthy();
  const input = screen.getByRole<HTMLInputElement>("textbox", { name: `Message ${BRAND.assistant}` });
  await waitFor(() => expect(input.disabled).toBe(false));
  expect(session.signIn).toHaveBeenCalledTimes(1);

  fireEvent.change(input, { target: { value: "Hello" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(chatStream).toHaveBeenCalledWith("Hello", { speak: false, lang: "en" }, expect.any(Function));
  act(() => emit({ type: "text", text: "Draft reply" }));
  expect(screen.getByText("Draft reply").getAttribute("aria-live")).toBe("polite");
  act(() => emit({ type: "reset" }));
  expect(screen.queryByText("Draft reply")).toBeNull();
  act(() => emit({ type: "text", text: "Second draft" }));

  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Stop" })); });
  expect(stopChat).toHaveBeenCalledTimes(1);
  await act(async () => { finish({ reply: "Stopped." }); });
  expect(screen.getByText("Stopped.")).toBeTruthy();
  expect(screen.queryByText("Second draft")).toBeNull();
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
});

it("shows a pending approval and sends its ID when Allow is clicked", async () => {
  const session = mockSession();
  const approve = vi.fn(async () => ({}));
  const client = { ...session, approve } as unknown as JarvisClient;
  render(<Compact client={client} />);
  await waitFor(() => expect(session.events).toHaveBeenCalledTimes(1));
  act(() => session.emitStatus({ pending: { id: "approval-1", summary: "Open a test file" } } as Status));
  expect(screen.getByText("Open a test file")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Deny" })).toBeTruthy();
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
  });
  expect(approve).toHaveBeenCalledWith("approval-1", true);
});
