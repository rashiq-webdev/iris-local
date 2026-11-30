// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient, PrivacyStatus } from "../api";
import type { ConnectDevice } from "../types";
import Devices from "./Devices";

const phone: ConnectDevice = {
  id: "phone-1",
  name: "Pixel 8",
  type: "phone",
  created: "2026-11-20T10:00:00Z",
  expires: "2027-11-20T10:00:00Z",
  trusted: true,
  preferred: false,
  grants: [],
  online: true,
  transport: "lan",
};

function renderDevices(devices: ConnectDevice[] = [phone], privacy: Partial<PrivacyStatus> = {}) {
  const client = {
    connectDevices: vi.fn<JarvisClient["connectDevices"]>().mockResolvedValue({
      devices, capabilities: { clipboard: "Share the clipboard" }, max: 5, types: ["phone", "tablet", "pc"],
    }),
    privacyStatus: vi.fn<JarvisClient["privacyStatus"]>().mockResolvedValue({
      supported: true, why: "", on: false, since: "", device: "", ended: "", end_reason: "",
      audio_muted: false, pending_restore: false,
      ...privacy,
    }),
    remoteAccess: vi.fn<JarvisClient["remoteAccess"]>().mockResolvedValue({
      installed: false, running: false, certificates: false, serving: false, address: "", next: [],
    }),
    lanStatus: vi.fn<JarvisClient["lanStatus"]>().mockResolvedValue({
      enabled: false, running: false, port: 8766, addresses: [], fingerprint: "", discovery: false, error: "",
    }),
    revokeDevice: vi.fn<JarvisClient["revokeDevice"]>().mockResolvedValue({ ok: true }),
  };
  render(<Devices client={client as unknown as JarvisClient} />);
  return client;
}

async function openRemoveDialog() {
  fireEvent.click(await screen.findByRole("button", { name: "Remove device" }));
  return screen.findByRole("dialog", { name: "Remove this device" });
}

async function answer(dialog: HTMLElement, name: string) {
  await act(async () => {
    fireEvent.click(within(dialog).getByRole("button", { name }));
  });
  await waitFor(() => expect(document.body.contains(dialog)).toBe(false));
}

describe("Devices", () => {
  beforeEach(() => {
    window.localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
  });

  afterEach(() => cleanup());

  it("lists the paired device and its online state on the Devices tab", async () => {
    renderDevices();
    const panel = screen.getByRole("tabpanel", { name: "Devices" });
    expect(await within(panel).findByRole("heading", { name: phone.name })).toBeTruthy();
    expect(within(panel).getByText("online · local network")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Devices", selected: true })).toBeTruthy();
  });

  it("opens Pair when there are no paired devices", async () => {
    renderDevices([]);
    expect(await screen.findByRole("tab", { name: "Pair", selected: true })).toBeTruthy();
    const panel = screen.getByRole("tabpanel", { name: "Pair" });
    expect(within(panel).getByRole("heading", { name: "Pair a device" })).toBeTruthy();
  });

  it("shows the Privacy Mode card on the Privacy & network tab", async () => {
    renderDevices();
    fireEvent.click(screen.getByRole("tab", { name: "Privacy & network" }));
    const panel = screen.getByRole("tabpanel", { name: "Privacy & network" });
    expect(await within(panel).findByRole("button", { name: "Turn on" })).toBeTruthy();
    expect(within(panel).getByRole("heading", { name: "Privacy Mode" })).toBeTruthy();
    expect(within(panel).queryByText("The PC's speakers are muted until Privacy Mode ends.")).toBeNull();
    expect(within(panel).queryByRole("alert")).toBeNull();
  });

  it("shows the speaker mute line during Privacy Mode", async () => {
    renderDevices([phone], { on: true, audio_muted: true });
    fireEvent.click(screen.getByRole("tab", { name: "Privacy & network" }));
    const panel = screen.getByRole("tabpanel", { name: "Privacy & network" });
    expect(await within(panel).findByText("The PC's speakers are muted until Privacy Mode ends.")).toBeTruthy();
    expect(within(panel).queryByRole("alert")).toBeNull();
  });

  it("warns about a pending speaker restore while Privacy Mode is off", async () => {
    renderDevices([phone], { pending_restore: true });
    fireEvent.click(screen.getByRole("tab", { name: "Privacy & network" }));
    const panel = screen.getByRole("tabpanel", { name: "Privacy & network" });
    expect((await within(panel).findByRole("alert")).textContent).toBe("Jarvis couldn't restore the speakers last time; it will try again.");
    expect(within(panel).queryByText("The PC's speakers are muted until Privacy Mode ends.")).toBeNull();
  });

  it.each([
    { action: "Remove", revokes: true },
    { action: "Cancel", revokes: false },
  ])("handles $action in the removal dialog", async ({ action, revokes }) => {
    const client = renderDevices();
    const dialog = await openRemoveDialog();
    expect(client.revokeDevice).not.toHaveBeenCalled();
    await answer(dialog, action);
    expect(client.revokeDevice).toHaveBeenCalledTimes(revokes ? 1 : 0);
    if (revokes) expect(client.revokeDevice).toHaveBeenCalledWith(phone.id);
  });
});
