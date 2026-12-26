// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import SecureScreen, { describe as explain, describeControl, type SecureScreenStatus } from "./SecureScreen";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
import { confirmAsk } from "../ui/ask";

const off: SecureScreenStatus = { on: false, installed: true };

afterEach(() => { cleanup(); vi.clearAllMocks(); });

function client(status: SecureScreenStatus = off) {
  return {
    secureScreen: vi.fn().mockResolvedValue(status),
    setSecureScreen: vi.fn().mockResolvedValue({ ok: true, on: true }),
    setSecureScreenControl: vi.fn().mockResolvedValue({ ok: true, on: true }),
    enrolPhone: vi.fn().mockResolvedValue({ ok: true, detail: "Approve the Windows administrator prompt." }),
  } as unknown as JarvisClient & { enrolPhone: ReturnType<typeof vi.fn>; secureScreen: ReturnType<typeof vi.fn>; setSecureScreen: ReturnType<typeof vi.fn>;
    setSecureScreenControl: ReturnType<typeof vi.fn> };
}

describe("SecureScreen", () => {
  it("shows the switch off by default with an honest description", async () => {
    render(<SecureScreen client={client()} />);
    const box = (await screen.findAllByRole("checkbox"))[0] as HTMLInputElement;
    expect(box.checked).toBe(false);
    expect(screen.getByText(/Nothing about the lock screen is shown/)).toBeTruthy();
  });

  it("is left out where this version has no unlock helper to set up", async () => {
    const c = client({ on: false, installed: false, helper: "missing", can_set_up: false });
    render(<SecureScreen client={c} />);
    await waitFor(() => expect(c.secureScreen).toHaveBeenCalled());
    await Promise.resolve();
    expect(screen.queryByText("Lock screen on your phone")).toBeNull();
    cleanup();
    render(<SecureScreen client={client({ on: false, installed: false, helper: "missing", can_set_up: true })} />);
    expect(await screen.findByRole("button", { name: "Set up unlock" })).toBeTruthy();
  });

  it("asks before turning on, and does nothing when declined", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client();
    render(<SecureScreen client={c} />);
    fireEvent.click((await screen.findAllByRole("checkbox"))[0]);
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.setSecureScreen).not.toHaveBeenCalled();
    expect(String(vi.mocked(confirmAsk).mock.calls[0][0])).toMatch(/PIN or password/);  // the warning names the real risk
  });

  it("sends the choice with confirmed=true after the owner agrees", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client();
    render(<SecureScreen client={c} />);
    fireEvent.click((await screen.findAllByRole("checkbox"))[0]);
    await waitFor(() => expect(c.setSecureScreen).toHaveBeenCalledWith(true, true));
  });

  it("turning it off needs no confirmation", async () => {
    const c = client({ on: true, installed: true });
    render(<SecureScreen client={c} />);
    fireEvent.click((await screen.findAllByRole("checkbox"))[0]);
    await waitFor(() => expect(c.setSecureScreen).toHaveBeenCalledWith(false, false));
    expect(confirmAsk).not.toHaveBeenCalled();
  });

  it("cannot be switched on while the helper is not set up, and says how to fix it", async () => {
    render(<SecureScreen client={client({ on: false, installed: false })} />);
    const box = (await screen.findAllByRole("checkbox"))[0] as HTMLInputElement;
    expect(box.disabled).toBe(true);
    expect(explain({ on: false, installed: false })).toMatch(/Set up unlock/);
  });
  it("has an Enrol a phone button that asks first, then opens the enrolment (still UAC and the phone's fingerprint)", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client({ on: true, installed: true, control: true, helper: "running" });
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByText("Enrol a phone"));
    await waitFor(() => expect(c.enrolPhone).toHaveBeenCalledWith(false, false));
    expect(String(vi.mocked(confirmAsk).mock.calls[0][0])).toMatch(/administrator approval/);
    expect(String(vi.mocked(confirmAsk).mock.calls[0][0])).toMatch(/fingerprint/);
    expect(await screen.findByText(/Approve the Windows administrator prompt/)).toBeTruthy();
  });

  it("has a Show typing key button that asks first and opens the key fingerprint window, enrolling nothing", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client({ on: true, installed: true, control: true, helper: "running" });
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByText("Show typing key"));
    await waitFor(() => expect(c.enrolPhone).toHaveBeenCalledWith(false, true));
    expect(String(vi.mocked(confirmAsk).mock.calls[0][0])).toMatch(/exactly the same/);
  });

  it("does not enrol when the owner declines, and hides the buttons while the helper is missing", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client({ on: true, installed: true, control: true, helper: "running" });
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByText("Enrol a phone"));
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.enrolPhone).not.toHaveBeenCalled();
    cleanup();
    render(<SecureScreen client={client({ on: true, installed: true, helper: "missing" })} />);
    await screen.findAllByRole("checkbox");
    expect(screen.queryByText("Enrol a phone")).toBeNull();
  });
  it("the control switch is separate, off by default, and cannot be turned on before viewing is on", async () => {
    render(<SecureScreen client={client({ on: false, installed: true, control: false })} />);
    const boxes = await screen.findAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.length).toBe(2);
    expect(boxes[1].checked).toBe(false);
    expect(boxes[1].disabled).toBe(true);
    expect(describeControl({ on: false, installed: true })).toMatch(/Turn on showing the lock screen first/);
  });

  it("asks before turning control on, names the real risks, and sends confirmed=true after the owner agrees", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client({ on: true, installed: true, control: false });
    render(<SecureScreen client={c} />);
    fireEvent.click((await screen.findAllByRole("checkbox"))[1]);
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.setSecureScreenControl).not.toHaveBeenCalled();
    const text = String(vi.mocked(confirmAsk).mock.calls[0][0]);
    expect(text).toMatch(/signed by the phone/);
    expect(text).toMatch(/administrator prompt/);
    vi.mocked(confirmAsk).mockResolvedValue(true);
    fireEvent.click((await screen.findAllByRole("checkbox"))[1]);
    await waitFor(() => expect(c.setSecureScreenControl).toHaveBeenCalledWith(true, true));
  });

  it("turning control off needs no confirmation", async () => {
    const c = client({ on: true, installed: true, control: true });
    render(<SecureScreen client={c} />);
    fireEvent.click((await screen.findAllByRole("checkbox"))[1]);
    await waitFor(() => expect(c.setSecureScreenControl).toHaveBeenCalledWith(false, false));
    expect(confirmAsk).not.toHaveBeenCalled();
    expect(describeControl({ on: true, installed: true, control: true })).toMatch(/enrolled/);
  });
});
