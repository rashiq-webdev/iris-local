// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, type JarvisClient } from "../api";
import type { PinAccess } from "../types";
import PinSignIn from "./PinSignIn";

afterEach(cleanup);

const usual: PinAccess = {
  remote_sign_in: true, grants: ["assistant"], suggest_off: false,
  choices: { assistant: "Talk to Iris", "screen.view": "See the PC screen" },
};

function open(access: PinAccess | Error) {
  const client = {
    pinAccess: vi.fn(async () => { if (access instanceof Error) throw access; return access; }),
    unlockPin: vi.fn(async () => ({ ...(access as PinAccess), locked: [] })),
    newPin: vi.fn(async () => ({ ok: true, pin: "48291637" })),
    setPinAccess: vi.fn(async (change: Partial<PinAccess>) => ({ ...(access as PinAccess), ...change })),
  };
  render(<PinSignIn client={client as unknown as JarvisClient} />);
  return client;
}

it("shows what a PIN browser may do and changes one ability at a time", async () => {
  const client = open(usual);
  const see = await screen.findByRole<HTMLInputElement>("checkbox", { name: "See the PC screen" });
  expect(see.checked).toBe(false);
  await act(async () => { fireEvent.click(see); });
  expect(client.setPinAccess).toHaveBeenCalledWith({ grants: ["assistant", "screen.view"] });
  expect(see.checked).toBe(true);
});

it("says that the PIN alone never approves an action", async () => {
  open(usual);
  expect(await screen.findByText(/never approve one/)).toBeTruthy();
});

it("turns PIN sign-in from other devices off, and hides the abilities then", async () => {
  const client = open(usual);
  const toggle = await screen.findByRole<HTMLInputElement>("switch", { name: "Sign in with the PIN from other devices" });
  await act(async () => { fireEvent.click(toggle); });
  expect(client.setPinAccess).toHaveBeenCalledWith({ remote_sign_in: false });
  expect(screen.queryByRole("checkbox", { name: "See the PC screen" })).toBeNull();
});

it("suggests turning it off once a phone with its own key is paired", async () => {
  open({ ...usual, suggest_off: true });
  expect(await screen.findByText(/You can turn this off now/)).toBeTruthy();
});

it("points out a short PIN, and makes a new one only after saying that phones are unpaired", async () => {
  const client = open({ ...usual, short_pin: true, locked: [] });
  expect(await screen.findByText(/Your call PIN is short/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Make a new PIN…" }));
  expect(client.newPin).not.toHaveBeenCalled();
  expect(screen.getByText(/unpairs every phone/)).toBeTruthy();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Make a new PIN and unpair" })); });
  expect(screen.getByLabelText("New call PIN").textContent).toBe("48291637");
});

it("keeps the PIN when the owner says no", async () => {
  const client = open({ ...usual, short_pin: true, locked: [] });
  fireEvent.click(await screen.findByRole("button", { name: "Make a new PIN…" }));
  fireEvent.click(screen.getByRole("button", { name: "Keep the PIN" }));
  expect(client.newPin).not.toHaveBeenCalled();
  expect(screen.queryByText(/unpairs every phone/)).toBeNull();
});

it("shows who is locked out by wrong PINs and lets them try again", async () => {
  const client = open({ ...usual, short_pin: false, locked: [{ who: "owner@example.com", until: null }] });
  expect(await screen.findByText(/owner@example.com/)).toBeTruthy();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Let them try again" })); });
  expect(client.unlockPin).toHaveBeenCalled();
  expect(screen.queryByText(/owner@example.com/)).toBeNull();
});

it("offers no new PIN when the server is older and doesn't know about it", async () => {
  open(usual);
  await screen.findByRole("switch", { name: "Sign in with the PIN from other devices" });
  expect(screen.queryByRole("button", { name: "Make a new PIN…" })).toBeNull();
});

it("shows nothing when the server is older and doesn't know this setting", async () => {
  const client = open(new ApiError(404, "Not Found"));
  await act(async () => {});
  expect(client.pinAccess).toHaveBeenCalled();
  expect(document.body.textContent).toBe("");
});
