// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PausedBanner } from "./nav";
import { BRAND } from "./branding";

afterEach(cleanup);

it("says Iris is paused and resumes it from the banner", async () => {
  const onResume = vi.fn(async () => ({ ok: true }));
  render(<PausedBanner onResume={onResume} />);
  expect(screen.getByRole("status").textContent).toContain(`${BRAND.assistant} is paused.`);
  fireEvent.click(screen.getByRole("button", { name: `Resume ${BRAND.assistant}` }));
  await waitFor(() => expect(onResume).toHaveBeenCalledOnce());
});

it("says so when resuming did not work, and lets you try again", async () => {
  const onResume = vi.fn(async () => { throw new Error("not reachable"); });
  render(<PausedBanner onResume={onResume} />);
  fireEvent.click(screen.getByRole("button", { name: `Resume ${BRAND.assistant}` }));
  await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Could not resume: not reachable"));
  expect(screen.getByRole<HTMLButtonElement>("button", { name: `Resume ${BRAND.assistant}` }).disabled).toBe(false);
});
