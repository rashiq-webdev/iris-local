// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import Reminders, { dueText } from "./Reminders";
import Tasks from "./Tasks";

afterEach(cleanup);

const empty = { reminders: [], watches: [], notifications: [] };

it("has labelled fields and confirms a reminder that was added", async () => {
  const addReminder = vi.fn(async () => ({ ok: true }));
  const client = { reminders: vi.fn(async () => empty), addReminder } as unknown as JarvisClient;
  render(<Reminders client={client} visible />);
  fireEvent.change(screen.getByLabelText("Remind me to"), { target: { value: "call home" } });
  fireEvent.change(screen.getByLabelText("When"), { target: { value: "6 pm" } });
  fireEvent.click(screen.getByRole("button", { name: "Add reminder" }));
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Reminder added: call home"));
  expect(addReminder).toHaveBeenCalledWith("6 pm", "call home", "none");
  expect(screen.getByLabelText<HTMLInputElement>("When").value).toBe("");
});

it("shows the server's reason and no confirmation when a reminder could not be added", async () => {
  const addReminder = vi.fn(async () => { throw new Error("I couldn't understand that time."); });
  const client = { reminders: vi.fn(async () => empty), addReminder } as unknown as JarvisClient;
  render(<Reminders client={client} visible />);
  fireEvent.change(screen.getByLabelText("Remind me to"), { target: { value: "call home" } });
  fireEvent.change(screen.getByLabelText("When"), { target: { value: "soonish" } });
  fireEvent.click(screen.getByRole("button", { name: "Add reminder" }));
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("I couldn't understand that time."));
  expect(screen.queryByText(/Reminder added/)).toBeNull();
  expect(screen.getByLabelText<HTMLInputElement>("When").value).toBe("soonish");
});

it("writes a due time as a date, and leaves text that is not a date alone", () => {
  expect(dueText("2026-12-25T18:00:00")).not.toContain("T18");
  expect(dueText("2026-12-25T18:00:00")).toContain("2026");
  expect(dueText("later")).toBe("later");
});

it("shows one calm line instead of filters and an empty table when nothing ever ran", async () => {
  const client = { tasks: vi.fn(async () => []), reminders: vi.fn(async () => empty) } as unknown as JarvisClient;
  render(<Tasks client={client} visible />);
  await waitFor(() => expect(screen.getByText(/Nothing is running in the background/)).toBeTruthy());
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(screen.queryByText("Task details")).toBeNull();
  expect(screen.getByLabelText("Remind me to")).toBeTruthy();
});
