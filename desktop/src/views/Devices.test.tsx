// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { IrisClient, PrivacyStatus } from "../api";
import type { ConnectDevice } from "../types";
import Devices, { PairPanel } from "./Devices";
import { BRAND } from "../branding";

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

function renderDevices(
  devices: ConnectDevice[] = [phone],
  privacy: Partial<PrivacyStatus> = {},
  pcAudioSettings = vi.fn<IrisClient["pcAudioSettings"]>().mockResolvedValue({ enabled: false }),
) {
  const client = {
    connectDevices: vi.fn<IrisClient["connectDevices"]>().mockResolvedValue({
      devices,
      capabilities: { clipboard: "Share the clipboard", input_share: "Share keyboard and mouse", pc_audio: "Listen to PC sound",
        pc_mic: "Hear this PC's microphone" },
      max: 5, types: ["phone", "tablet", "pc"],
    }),
    pcAudioSettings,
    pcMicSettings: vi.fn<IrisClient["pcMicSettings"]>().mockResolvedValue({ enabled: false }),
    pcCamSettings: vi.fn<IrisClient["pcCamSettings"]>().mockResolvedValue({ enabled: false }),
    setPcCam: vi.fn<IrisClient["setPcCam"]>().mockImplementation(async (enabled) => ({ enabled })),
    setPcMic: vi.fn<IrisClient["setPcMic"]>().mockImplementation(async (enabled) => ({ enabled })),
    setPcAudio: vi.fn<IrisClient["setPcAudio"]>().mockImplementation((enabled) => Promise.resolve({ enabled })),
    inputShareStatus: vi.fn<IrisClient["inputShareStatus"]>().mockResolvedValue({ phase: "idle" }),
    startInputShare: vi.fn<IrisClient["startInputShare"]>().mockResolvedValue({ phase: "starting", device: phone.id }),
    stopInputShare: vi.fn<IrisClient["stopInputShare"]>().mockResolvedValue({ phase: "idle" }),
    privacyStatus: vi.fn<IrisClient["privacyStatus"]>().mockResolvedValue({
      supported: true, why: "", on: false, since: "", device: "", ended: "", end_reason: "",
      audio_muted: false, pending_restore: false,
      ...privacy,
    }),
    phoneAccessSetup: vi.fn<IrisClient["phoneAccessSetup"]>().mockResolvedValue({
      running: false, step: "", message: "", link: "", error: "", done: false }),
    remoteAccess: vi.fn<IrisClient["remoteAccess"]>().mockResolvedValue({
      installed: false, running: false, certificates: false, serving: false, address: "", next: [],
    }),
    lanStatus: vi.fn<IrisClient["lanStatus"]>().mockResolvedValue({
      enabled: false, running: false, port: 8766, addresses: [], fingerprint: "", discovery: false, error: "",
    }),
    pinAccess: vi.fn<IrisClient["pinAccess"]>().mockResolvedValue({ remote_sign_in: true, grants: ["assistant"], choices: {}, suggest_off: false }),
    revokeDevice: vi.fn<IrisClient["revokeDevice"]>().mockResolvedValue({ ok: true }),
    updateDevice: vi.fn<IrisClient["updateDevice"]>().mockResolvedValue({ ok: true, device: devices[0] }),
    setSecureScreen: vi.fn(),
    setSecureScreenControl: vi.fn(),
  };
  render(<Devices client={client as unknown as IrisClient} />);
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

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("lists the paired device and its online state on the Devices tab", async () => {
    renderDevices();
    const panel = screen.getByRole("tabpanel", { name: "Devices" });
    expect(await within(panel).findByRole("heading", { name: phone.name })).toBeTruthy();
    expect(within(panel).getByText("online · local network")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Devices", selected: true })).toBeTruthy();
    expect(within(panel).queryByRole("button", { name: "Start" })).toBeNull();
  });

  it("says that a phone which only knows the PIN can't approve, and nothing for a paired one", async () => {
    const text = /can say no but not approve anything/;
    renderDevices([{ ...phone, trusted: false, by_pin: true }]);
    expect(await screen.findByText(text)).toBeTruthy();
    cleanup();
    renderDevices();
    await screen.findByRole("button", { name: "Remove device" });
    expect(screen.queryByText(text)).toBeNull();
  });

  it("loads the PC sound setting and lists the phone's PC sound permission", async () => {
    const read = vi.fn<IrisClient["pcAudioSettings"]>().mockResolvedValue({ enabled: true });
    const client = renderDevices([{ ...phone, grants: ["pc_audio"] }], {}, read);
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC sound on phones (preview)" });
    expect(toggle.disabled).toBe(true);
    await waitFor(() => expect(toggle.checked).toBe(true));
    expect(toggle.disabled).toBe(false);
    expect(read).toHaveBeenCalled();
    expect(client.setPcAudio).not.toHaveBeenCalled();
    expect((await screen.findByRole<HTMLInputElement>("checkbox", { name: "Listen to PC sound" })).checked).toBe(true);
  });

  it("switches microphone sharing independently of PC sound and the phone grant", async () => {
    const client = renderDevices([{ ...phone, grants: ["pc_audio"] }]);
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC microphone on phones (preview)" });
    await waitFor(() => expect(toggle.disabled).toBe(false));
    expect(toggle.checked).toBe(false);
    await act(async () => { fireEvent.click(toggle); });
    expect(toggle.checked).toBe(true);
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "Hear this PC's microphone" }).checked).toBe(false);
    await act(async () => { fireEvent.click(toggle); });
    expect(client.setPcMic.mock.calls).toEqual([[true], [false]]);
    expect(client.setPcAudio).not.toHaveBeenCalled();
  });

  it("switches the PC camera on and off, separately from sound and microphone", async () => {
    const client = renderDevices([{ ...phone, grants: ["pc_audio"] }]);
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC camera on phones (preview)" });
    await waitFor(() => expect(toggle.disabled).toBe(false));
    expect(toggle.checked).toBe(false);
    await act(async () => { fireEvent.click(toggle); });
    expect(toggle.checked).toBe(true);
    await act(async () => { fireEvent.click(toggle); });
    expect(client.setPcCam.mock.calls).toEqual([[true], [false]]);
    expect(client.setPcMic).not.toHaveBeenCalled();
    expect(client.setPcAudio).not.toHaveBeenCalled();
  });

  it("turns PC sound on and off", async () => {
    const client = renderDevices();
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC sound on phones (preview)" });
    await waitFor(() => expect(toggle.disabled).toBe(false));
    expect(toggle.checked).toBe(false);

    await act(async () => { fireEvent.click(toggle); });
    expect(client.setPcAudio).toHaveBeenNthCalledWith(1, true);
    expect(toggle.checked).toBe(true);
    await act(async () => { fireEvent.click(toggle); });
    expect(client.setPcAudio).toHaveBeenNthCalledWith(2, false);
    expect(toggle.checked).toBe(false);
  });

  it("shows read errors and lets the PC sound setting be loaded again", async () => {
    const read = vi.fn<IrisClient["pcAudioSettings"]>()
      .mockRejectedValueOnce(new Error("Couldn't read PC sound."))
      .mockResolvedValue({ enabled: true });
    renderDevices([phone], {}, read);
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC sound on phones (preview)" });
    expect((await screen.findByRole("alert")).textContent).toBe("Couldn't read PC sound.");
    expect(toggle.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(toggle.checked).toBe(true));
    expect(toggle.disabled).toBe(false);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows write errors and keeps the last saved PC sound setting", async () => {
    const client = renderDevices();
    const toggle = screen.getByRole<HTMLInputElement>("switch", { name: "PC sound on phones (preview)" });
    await waitFor(() => expect(toggle.disabled).toBe(false));
    client.setPcAudio.mockRejectedValueOnce(new Error(`${BRAND.assistant} is paused. Tap Resume first.`));
    fireEvent.click(toggle);
    expect((await screen.findByRole("alert")).textContent).toBe(`${BRAND.assistant} is paused. Tap Resume first.`);
    expect(toggle.checked).toBe(false);
    expect(toggle.disabled).toBe(false);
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
    expect((await within(panel).findByRole("alert")).textContent).toBe(`${BRAND.assistant} couldn't restore the speakers last time; it will try again.`);
    expect(within(panel).queryByText("The PC's speakers are muted until Privacy Mode ends.")).toBeNull();
  });

  it("starts at the chosen edge, polls while active, and stops from another tab", async () => {
    const client = renderDevices([{ ...phone, grants: ["input_share"] }]);
    await screen.findByText("Keyboard and mouse sharing is off.");
    const start = screen.getByRole("button", { name: "Start" });
    const stop = screen.getByRole<HTMLButtonElement>("button", { name: "Stop" });
    expect(stop.disabled).toBe(false);

    vi.useFakeTimers();
    client.inputShareStatus.mockResolvedValue({ phase: "starting", device: phone.id });
    fireEvent.change(screen.getByLabelText("PC screen edge"), { target: { value: "bottom" } });
    await act(async () => { fireEvent.click(start); });
    expect(client.startInputShare).toHaveBeenCalledWith(phone.id, "bottom");
    expect(screen.getByText("Keyboard and mouse sharing is active with Pixel 8 (starting).")).toBeTruthy();

    const reads = client.inputShareStatus.mock.calls.length;
    client.inputShareStatus.mockResolvedValue({ phase: "forwarding", device: phone.id });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(client.inputShareStatus).toHaveBeenCalledTimes(reads + 1);
    expect(screen.getByText("Keyboard and mouse sharing is active with Pixel 8 (sending input).")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Privacy & network" }));
    client.inputShareStatus.mockResolvedValue({ phase: "idle" });
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Stop" })); });
    expect(client.stopInputShare).toHaveBeenCalledOnce();
    expect(screen.getByText("Keyboard and mouse sharing is off.")).toBeTruthy();
    const readsAfterStop = client.inputShareStatus.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(client.inputShareStatus).toHaveBeenCalledTimes(readsAfterStop);
  });

  it("shows start and stop errors and keeps Stop available", async () => {
    const client = renderDevices([{ ...phone, grants: ["input_share"] }]);
    await screen.findByText("Keyboard and mouse sharing is off.");
    client.startInputShare.mockRejectedValueOnce(new Error("The device is offline."));
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect((await screen.findByRole("alert")).textContent).toBe("The device is offline.");

    const stop = screen.getByRole<HTMLButtonElement>("button", { name: "Stop" });
    client.stopInputShare.mockRejectedValueOnce(new Error("Couldn’t stop sharing."));
    fireEvent.click(stop);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Couldn’t stop sharing."));
    expect(stop.disabled).toBe(false);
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

  describe("Enable all permissions", () => {
    const CAPS = ["clipboard", "input_share", "pc_audio", "pc_mic"];

    async function open(name: string) {
      fireEvent.click(await screen.findByRole("button", { name }));
      return screen.findByRole("dialog");
    }

    it("is not shown when no device is paired", async () => {
      renderDevices([]);
      fireEvent.click(await screen.findByRole("tab", { name: "Devices" }));
      expect(await screen.findByRole("button", { name: /Pair your first device/ })).toBeTruthy();   // an empty list offers the next step
      expect(screen.queryByRole("button", { name: "Enable all permissions" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Turn all off" })).toBeNull();
    });

    it("asks first, names the sensitive abilities and what is not included, and changes nothing on Cancel", async () => {
      const client = renderDevices();
      const dialog = await open("Enable all permissions");
      const text = dialog.textContent ?? "";
      for (const word of ["lock screen", "unlocking or switching", "controlling the PC", "camera", "microphone", "AI models",
        "PC sound", "Not included", "Security"]) expect(text).toContain(word);
      await answer(dialog, "Cancel");
      expect(client.updateDevice).not.toHaveBeenCalled();
      expect(client.setPcAudio).not.toHaveBeenCalled();
      expect(client.setPcMic).not.toHaveBeenCalled();
      expect(client.setPcCam).not.toHaveBeenCalled();
    });

    it("on confirm allows every ability of that device and turns on the three PC switches, never the lock-screen settings", async () => {
      const client = renderDevices();
      const dialog = await open("Enable all permissions");
      await answer(dialog, "Enable all");
      expect(client.updateDevice).toHaveBeenCalledTimes(1);
      expect(client.updateDevice).toHaveBeenCalledWith(phone.id, { grants: CAPS });
      expect(client.setPcAudio).toHaveBeenCalledWith(true);
      expect(client.setPcMic).toHaveBeenCalledWith(true);
      expect(client.setPcCam).toHaveBeenCalledWith(true);
      expect(client.setSecureScreen).not.toHaveBeenCalled();
      expect(client.setSecureScreenControl).not.toHaveBeenCalled();
      const result = await screen.findByRole("status", { name: "Result" });
      expect(result.textContent).toContain("all 4 abilities allowed");
      expect(result.textContent).toContain("PC camera on phones: on");
    });

    it("reports a failing call with the server's message and carries on with the rest", async () => {
      const client = renderDevices();
      client.setPcMic.mockRejectedValueOnce(new Error(`${BRAND.assistant} is paused`));
      const dialog = await open("Enable all permissions");
      await answer(dialog, "Enable all");
      const result = await screen.findByRole("status", { name: "Result" });
      expect(result.textContent).toContain(`PC microphone on phones: not turned on (${BRAND.assistant} is paused)`);
      expect(result.textContent).toContain("PC camera on phones: on");
      expect(client.setPcCam).toHaveBeenCalledWith(true);

      cleanup();
      const second = renderDevices();
      second.updateDevice.mockRejectedValueOnce(new Error("Not allowed"));
      const again = await open("Enable all permissions");
      await answer(again, "Enable all");
      const text = (await screen.findByRole("status", { name: "Result" })).textContent ?? "";
      expect(text).toContain("abilities not changed (Not allowed)");
      expect(second.setPcAudio).toHaveBeenCalledWith(true);  // the PC switches are still tried
    });

    it("Turn all off clears this device's abilities only after a confirmation and leaves the PC switches alone", async () => {
      const client = renderDevices([{ ...phone, grants: ["clipboard"] }]);
      const dialog = await open("Turn all off");
      await answer(dialog, "Cancel");
      expect(client.updateDevice).not.toHaveBeenCalled();
      const confirm = await open("Turn all off");
      await answer(confirm, "Turn all off");
      expect(client.updateDevice).toHaveBeenCalledWith(phone.id, { grants: [] });
      expect(client.setPcAudio).not.toHaveBeenCalled();
      expect(client.setPcCam).not.toHaveBeenCalled();
    });
  });
});

describe("the pairing panel", () => {
  afterEach(() => cleanup());

  it("says so when a device could not be removed, so a lost phone never looks blocked while it isn't", async () => {
    const client = renderDevices();
    client.revokeDevice.mockRejectedValue(new Error("The PC did not answer."));
    await answer(await openRemoveDialog(), "Remove");
    expect(await screen.findByText(`${phone.name} was NOT removed: The PC did not answer.`)).toBeTruthy();
  });

  it("says that a new device can only talk to the assistant, before and after pairing", async () => {
    const client = { startPairing: vi.fn(async () => ({ ok: true, code: "123456", expires_in: 300, qr_svg: "", link: "", check_code: "" })) };
    const panel = (count: number) => <PairPanel client={client as unknown as IrisClient} onPaired={() => {}} count={count} />;
    const { rerender } = render(panel(0));
    expect(screen.getByText(/At first it can only talk to .*Switch on what else it may do in the Devices tab/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
    await screen.findByLabelText("Pairing code");
    rerender(panel(1));
    expect(await screen.findByText(/^Paired\. It can only talk to .* switch that on in the Devices tab/)).toBeTruthy();
  });

  it("shows the check code beside the code when the home-network listener is on, and not otherwise", async () => {
    const started = { ok: true, code: "123456", expires_in: 300, qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'/>", link: "jarvis-connect://pair?v=2" };
    const withListener = { startPairing: vi.fn(async () => ({ ...started, check_code: "ABAB-ABAB-ABAB-ABAB-ABAB" })) };
    const { unmount } = render(<PairPanel client={withListener as unknown as IrisClient} onPaired={() => {}} count={0} />);
    fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
    expect(await screen.findByLabelText("Check code")).toBeTruthy();
    expect(screen.getByLabelText("Check code").textContent).toBe("ABAB-ABAB-ABAB-ABAB-ABAB");
    expect(screen.getByText(/If it differs, stop: do not pair/)).toBeTruthy();
    unmount();
    const without = { startPairing: vi.fn(async () => ({ ...started, check_code: "" })) };
    render(<PairPanel client={without as unknown as IrisClient} onPaired={() => {}} count={0} />);
    fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
    await screen.findByLabelText("Pairing code");
    expect(screen.queryByLabelText("Check code")).toBeNull();
  });
});

describe("another PC as a device", () => {
  it("is offered only what a PC can use, and turning all on leaves this PC's sound, microphone and camera switches alone", async () => {
    const pc: ConnectDevice = { ...phone, id: "pc-1", name: "Study PC", type: "pc", grants: ["assistant"] };
    const view = renderDevices([pc]);
    view.connectDevices = vi.fn().mockResolvedValue({ devices: [pc], max: 5, types: ["pc"], capabilities: {
      assistant: "Talk", "screen.view": "See the PC screen", "screen.secure": "See the lock screen", mirror: "Show this phone", pc_mic: "Hear this PC's microphone" } });
    fireEvent.click(await screen.findByRole("button", { name: "Refresh" }));
    await screen.findByLabelText("See the PC screen");
    expect(screen.queryByLabelText("Show this phone")).toBeNull();
    expect(screen.queryByLabelText("See the lock screen")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Enable all permissions" }));
    fireEvent.click(await screen.findByRole("button", { name: "Enable all", hidden: true }));
    await waitFor(() => expect(view.updateDevice).toHaveBeenCalledWith("pc-1", { grants: ["assistant", "screen.view"] }));
    expect(view.setPcMic).not.toHaveBeenCalled();
  });
});
