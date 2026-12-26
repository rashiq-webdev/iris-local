// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JarvisClient } from "../api";
import type { UpdateCheck } from "../types";
import { VERSION } from "../version";
import About from "./About";


afterEach(cleanup);

async function checked(result: Partial<UpdateCheck>) {
  const client = new JarvisClient();
  vi.spyOn(client, "health").mockResolvedValue({ ok: true, api: 1, version: "2.0.0-beta.4", build: "test-build" });
  const check = vi.spyOn(client, "checkUpdates")
    .mockResolvedValue({ current: "2.0.0-beta.4", known: true, latest: null, newer: false, url: null, assets: [], ...result });
  render(<About client={client} />);
  await screen.findByText("2.0.0-beta.4 (build test-build)");
  expect(check).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  await waitFor(() => expect(check).toHaveBeenCalledTimes(1));
}

it("shows the full version of the app, beta number included", async () => {
  await checked({});
  expect(VERSION).toMatch(/^\d+\.\d+\.\d+(-beta\.\d+(\.\d+)?)?$/);
  expect(screen.getByText(VERSION)).toBeTruthy();
});

it("checks for updates only after the user presses the button", async () => {
  await checked({ latest: "2.0.0-beta.4" });
  expect(await screen.findByText("You have the latest version (2.0.0-beta.4).")).toBeTruthy();
});

it("offers a newer beta with its page", async () => {
  await checked({ latest: "2.0.0-beta.5", newer: true, url: "https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.5" });
  expect(await screen.findByText(/2\.0\.0-beta\.5 is available/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "View release on GitHub" }).getAttribute("href")).toMatch(/v2\.0\.0-beta\.5$/);
});

it("never calls a copy that can't name its beta up to date", async () => {
  const url = "https://github.com/rashiq-webdev/iris-local/releases/tag/v2.0.0-beta.5";
  await checked({ current: "2.0.0", known: false, latest: "2.0.0-beta.5", newer: null, url });
  expect(await screen.findByText(/can't tell which beta it is/)).toBeTruthy();
  expect(screen.getByText(/The newest version is 2\.0\.0-beta\.5/)).toBeTruthy();
  expect(screen.queryByText(/latest version/)).toBeNull();
  expect(screen.getByRole("link", { name: "view release on GitHub" }).getAttribute("href")).toBe(url);
});

it("treats the answer of an older server, which has no beta number, the same way", async () => {
  await checked({ current: "2.0.0", known: undefined, latest: "2.0.0" });
  expect(await screen.findByText(/can't tell which beta it is/)).toBeTruthy();
  expect(screen.queryByText(/latest version/)).toBeNull();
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
