// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JarvisClient } from "../api";
import About from "./About";

vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "2.0.0" }));

afterEach(cleanup);

it("checks for updates only after the user presses the button", async () => {
  const client = new JarvisClient();
  vi.spyOn(client, "health").mockResolvedValue({ ok: true, api: 1, build: "test-build" });
  const check = vi.spyOn(client, "checkUpdates").mockResolvedValue({
    current: "2.0.0",
    latest: "2.0.0",
    newer: false,
    url: null,
    assets: [],
  });

  render(<About client={client} />);
  await screen.findByText("test-build");
  await waitFor(() => expect(screen.getByText("2.0.0")).toBeTruthy());
  expect(check).not.toHaveBeenCalled();
  expect(screen.queryByText("You have the latest version (2.0.0).")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));

  expect(await screen.findByText("You have the latest version (2.0.0).")).toBeTruthy();
  expect(check).toHaveBeenCalledTimes(1);
});

import { BRAND } from "../branding";
import { freshStatus } from "./setupFixture";

function withSetup(status: ReturnType<typeof freshStatus>) {
  const calls: string[] = [];
  const client = new JarvisClient();
  vi.spyOn(client, "health").mockResolvedValue({ ok: true, api: 1, build: "b" });
  vi.spyOn(client, "request").mockImplementation((async (path: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${path} ${init?.body ?? ""}`.trim());
    if (init?.body && JSON.parse(String(init.body)).op === "restart") return { ...status, completed: false, needs_setup: true };
    return status;
  }) as never);
  return { client, calls };
}

it("shows the setup status and 'Resume setup' continues where it stopped without resetting anything", async () => {
  const { client, calls } = withSetup({ ...freshStatus(), steps: { ...freshStatus().steps, welcome: "done" } });
  const opened = vi.fn();
  window.addEventListener("iris-resume-setup", opened);
  render(<About client={client} />);
  expect(await screen.findByText(/Setup isn't finished: 9 of 10 steps left/)).toBeTruthy();
  expect(screen.getByRole("heading", { name: BRAND.setup })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Resume setup" }));
  await waitFor(() => expect(opened).toHaveBeenCalled());
  expect(calls.some((call) => call.includes("restart"))).toBe(false);
  window.removeEventListener("iris-resume-setup", opened);
});

it("'Run setup again' only sets the steps back to pending, then opens setup", async () => {
  const { client, calls } = withSetup({ ...freshStatus(), completed: true, needs_setup: false, resume_at: null });
  const opened = vi.fn();
  window.addEventListener("iris-resume-setup", opened);
  render(<About client={client} />);
  expect(await screen.findByText(/Setup is complete/)).toBeTruthy();
  expect(screen.getByText(/changes nothing you installed or chose/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Run setup again" }));
  await waitFor(() => expect(opened).toHaveBeenCalled());
  expect(calls.filter((call) => call.startsWith("POST"))).toEqual(['POST /api/v1/setup/update {"op":"restart"}']);
  window.removeEventListener("iris-resume-setup", opened);
});
