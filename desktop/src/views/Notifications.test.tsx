// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { ConnectDevice, PhoneNotification } from "../types";
import Notifications from "./Notifications";

const phone: ConnectDevice = {
  id: "phone-1",
  name: "Pixel 8",
  type: "phone",
  created: "2026-11-20T10:00:00Z",
  expires: "2027-11-20T10:00:00Z",
  trusted: true,
  preferred: false,
  grants: ["notifications"],
  online: true,
};

function renderNotifications() {
  const notification: PhoneNotification = {
    key: "calendar-1",
    package: "com.google.android.calendar",
    app: "Calendar",
    title: "Team sync",
    text: "Starts in 10 minutes",
    hidden: false,
    time: Math.floor(Date.now() / 1000),
  };
  const client = {
    phoneNotifications: vi.fn<JarvisClient["phoneNotifications"]>().mockResolvedValue({
      devices: [{ id: phone.id, name: phone.name, items: [notification] }], muted: [], toast: false,
    }),
    clipboardState: vi.fn<JarvisClient["clipboardState"]>().mockResolvedValue({ auto: [], history: [] }),
    connectDevices: vi.fn<JarvisClient["connectDevices"]>().mockResolvedValue({
      devices: [phone], capabilities: { notifications: "Show phone notifications on the PC" },
      max: 5, types: ["phone", "tablet", "pc"],
    }),
    callsOverview: vi.fn<JarvisClient["callsOverview"]>().mockResolvedValue({ devices: {} }),
    changePhoneNotifications: vi.fn<JarvisClient["changePhoneNotifications"]>().mockResolvedValue({ ok: true }),
  };
  render(<Notifications client={client as unknown as JarvisClient} />);
  return client;
}

describe("Notifications", () => {
  beforeEach(() => {
    window.localStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
  });

  afterEach(() => cleanup());

  it("turning the clipboard switch ON saves ON (it used to save OFF after the question)", async () => {
    const client = {
      phoneNotifications: vi.fn().mockResolvedValue({ devices: [], muted: [], toast: false }),
      clipboardState: vi.fn().mockResolvedValue({ auto: [], history: [] }),
      connectDevices: vi.fn().mockResolvedValue({
        devices: [{ ...phone, grants: ["clipboard"] }], capabilities: {}, max: 5, types: ["phone"] }),
      callsOverview: vi.fn().mockResolvedValue({ devices: {} }),
      changeClipboard: vi.fn().mockResolvedValue({ ok: true }),
    };
    render(<Notifications client={client as unknown as JarvisClient} />);
    fireEvent.click(await screen.findByRole("checkbox", { name: /Send the PC's copies to Pixel 8/ }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "OK" }));
    await vi.waitFor(() => expect(client.changeClipboard).toHaveBeenCalledWith({ device: "phone-1", on: true }));
  });

  it("lists the phone notification and dismisses it by device and key", async () => {
    const client = renderNotifications();
    expect(await screen.findByRole("heading", { name: phone.name })).toBeTruthy();
    const row = within(screen.getByRole("listitem"));
    expect(row.getByText("Calendar")).toBeTruthy();
    expect(row.getByText("· Team sync")).toBeTruthy();
    await act(async () => fireEvent.click(row.getByRole("button", { name: "Dismiss" })));
    expect(client.changePhoneNotifications).toHaveBeenCalledExactlyOnceWith({
      op: "dismiss", device: phone.id, key: "calendar-1",
    });
  });
});
