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
