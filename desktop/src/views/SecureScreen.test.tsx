// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import SecureScreen, { describe as explain, type SecureScreenStatus } from "./SecureScreen";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn() }));
import { confirmAsk } from "../ui/ask";

const off: SecureScreenStatus = { on: false, installed: true };

afterEach(() => { cleanup(); vi.clearAllMocks(); });

function client(status: SecureScreenStatus = off) {
  return {
    secureScreen: vi.fn().mockResolvedValue(status),
    setSecureScreen: vi.fn().mockResolvedValue({ ok: true, on: true }),
  } as unknown as JarvisClient & { secureScreen: ReturnType<typeof vi.fn>; setSecureScreen: ReturnType<typeof vi.fn> };
}

describe("SecureScreen", () => {
  it("shows the switch off by default with an honest description", async () => {
    render(<SecureScreen client={client()} />);
    const box = await screen.findByRole("checkbox") as HTMLInputElement;
    expect(box.checked).toBe(false);
    expect(screen.getByText(/Nothing about the lock screen is shown/)).toBeTruthy();
  });

  it("asks before turning on, and does nothing when declined", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(false);
    const c = client();
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByRole("checkbox"));
    await waitFor(() => expect(confirmAsk).toHaveBeenCalledOnce());
    expect(c.setSecureScreen).not.toHaveBeenCalled();
    expect(String(vi.mocked(confirmAsk).mock.calls[0][0])).toMatch(/PIN or password/);  // the warning names the real risk
  });

  it("sends the choice with confirmed=true after the owner agrees", async () => {
    vi.mocked(confirmAsk).mockResolvedValue(true);
    const c = client();
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByRole("checkbox"));
    await waitFor(() => expect(c.setSecureScreen).toHaveBeenCalledWith(true, true));
  });

  it("turning it off needs no confirmation", async () => {
    const c = client({ on: true, installed: true });
    render(<SecureScreen client={c} />);
    fireEvent.click(await screen.findByRole("checkbox"));
    await waitFor(() => expect(c.setSecureScreen).toHaveBeenCalledWith(false, false));
    expect(confirmAsk).not.toHaveBeenCalled();
  });

  it("cannot be switched on while the helper is not set up, and says how to fix it", async () => {
    render(<SecureScreen client={client({ on: false, installed: false })} />);
    const box = await screen.findByRole("checkbox") as HTMLInputElement;
    expect(box.disabled).toBe(true);
    expect(explain({ on: false, installed: false })).toMatch(/setup-unlock\.ps1 -Update/);
  });
});
