// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { PhoneAccessJob, RemoteAccess } from "../types";
import { PairPanel, PhoneAccessPanel, PhoneAccessSetup } from "./Devices";
import { BRAND } from "../branding";

const ask = vi.hoisted(() => vi.fn());
vi.mock("../ui/ask", async (real) => ({ ...await real<object>(), confirmAsk: ask }));
afterEach(cleanup);

function renderPanel(access: RemoteAccess) {
  const client = { remoteAccess: async () => access, phoneAccessSetup: async () => idle } as unknown as JarvisClient;
  render(<PhoneAccessPanel client={client} />);
}

const idle: PhoneAccessJob = { running: false, step: "", message: "", link: "", error: "", done: false };

it("sets it up with one button: asks first, shows Tailscale's page, then hands over the address", async () => {
  const link = "https://login.tailscale.com/a/abc123";
  let job: PhoneAccessJob = idle;
  const change = vi.fn(async (stop: boolean) => job = stop ? idle : { ...idle, running: true, step: "sign_in", message: "Sign in on the page.", link });
  const ready = vi.fn();
  const client = { phoneAccessSetup: async () => job, changePhoneAccessSetup: change } as unknown as JarvisClient;
  ask.mockResolvedValueOnce(false).mockResolvedValue(true);
  render(<PhoneAccessSetup client={client} onReady={ready} every={5} />);
  const button = await screen.findByRole("button", { name: "Set up phone access" });
  fireEvent.click(button);
  await waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
  expect(change).not.toHaveBeenCalled();                      // said no
  fireEvent.click(button);
  expect(await screen.findByText(link)).toBeTruthy();
  expect(change).toHaveBeenCalledWith(false);
  job = { ...idle, error: "Tailscale is not signed in yet.", link: "" };
  expect(await screen.findByRole("button", { name: "Continue" })).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("not signed in");
  job = { ...idle, done: true };
  change.mockImplementation(async () => job);
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  await waitFor(() => expect(ready).toHaveBeenCalled());
});

it(`shows this PC's address when ${BRAND.assistant} is on the user's tailnet`, async () => {
  renderPanel({ installed: true, running: true, certificates: true, serving: true,
    address: "https://my-pc.example-tailnet.ts.net", next: ["On the phone: install Tailscale."] });
  expect((await screen.findByLabelText("This PC's address")).textContent).toBe("https://my-pc.example-tailnet.ts.net");
  expect(screen.getByRole("button", { name: "Copy" })).toBeTruthy();
});

it("tells how to use a code that only carries the address, and warns when a new phone has no way in", async () => {
  const base = { ok: true, code: "123456", expires_in: 300, qr_svg: "", link: "" };
  const start = vi.fn().mockResolvedValueOnce({ ...base, qr_needs_code: true, reachable: true })
    .mockResolvedValueOnce({ ...base, qr_needs_code: false, reachable: false });
  const client = { startPairing: start } as unknown as JarvisClient;
  const first = render(<PairPanel client={client} count={0} onPaired={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
  expect(await screen.findByText(/It gives the app this PC's address/)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  first.unmount();
  render(<PairPanel client={client} count={0} onPaired={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
  expect((await screen.findByRole("alert")).textContent).toContain("Set up phone access first");
});

it("a code that needs the digits also shows the address to type and a code for a phone paired before", async () => {
  const started = { ok: true, code: "123456", expires_in: 300, qr_svg: "<svg/>", link: "", qr_needs_code: true, reachable: true,
    address: "https://my-pc.example.ts.net", again_qr_svg: "<svg/>" };
  const client = { startPairing: async () => started } as unknown as JarvisClient;
  render(<PairPanel client={client} count={0} onPaired={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: /Pair a new device/ }));
  expect((await screen.findByLabelText("Address to type")).textContent).toBe("my-pc.example.ts.net");
  expect(screen.getByAltText("QR code for a phone that was paired before")).toBeTruthy();
});

it("tells what a new phone needs before the 5-minute code is made", async () => {
  const client = { remoteAccess: async () => ({ app_page: "https://openiris.in/download/#android", app_qr_svg: "<svg/>" }) } as unknown as JarvisClient;
  render(<PairPanel client={client} count={0} onPaired={() => undefined} />);
  expect(await screen.findByAltText("QR code of the app's download page")).toBeTruthy();
  expect(screen.getByText(/Install Tailscale from the Play Store/)).toBeTruthy();
});

it("a login of another account and a failed check are not hidden behind the address", async () => {
  const ready = { installed: true, running: true, certificates: true, serving: true, address: "https://my-pc.example.ts.net", next: [] };
  renderPanel({ ...ready, other_login: "old@example.com" });
  expect((await screen.findByRole("alert")).textContent).toContain("old@example.com");
  expect(screen.getByRole("button", { name: "Set up phone access" })).toBeTruthy();
  cleanup();
  const failed = { remoteAccess: async () => ready, phoneAccessSetup: async () => ({ ...idle, error: "It does not answer yet." }) };
  render(<PhoneAccessPanel client={failed as unknown as JarvisClient} />);
  expect((await screen.findByRole("alert")).textContent).toContain("does not answer yet");
  expect(screen.getByRole("button", { name: "Continue" })).toBeTruthy();
  cleanup();
  renderPanel(ready);
  await screen.findByLabelText("This PC's address");
  expect(screen.queryByRole("button", { name: "Set up phone access" })).toBeNull();
});

it("shows the steps and no address when Tailscale isn't set up", async () => {
  renderPanel({ installed: false, running: false, certificates: false, serving: false, address: "",
    next: ["Install Tailscale on this PC."] });
  expect(await screen.findByText(/Tailscale isn't installed on this PC/)).toBeTruthy();
  expect(screen.getByText("Install Tailscale on this PC.")).toBeTruthy();
  expect(screen.queryByLabelText("This PC's address")).toBeNull();
});

it("offers a button, not only a command, when anyone on the tailnet can still open the sign-in page", async () => {
  const command = 'Let only your own login in: powershell -File "remote-call.ps1" AllowLogin';
  const change = vi.fn(async () => ({ ...idle, running: true, message: "Letting your own devices reach it." }));
  const client = { remoteAccess: async () => ({ installed: true, running: true, certificates: true, serving: true,
    address: "https://my-pc.example.ts.net", open_to_tailnet: true, next: [command, "On the phone: install Tailscale."] }),
    phoneAccessSetup: async () => idle, changePhoneAccessSetup: change } as unknown as JarvisClient;
  ask.mockResolvedValue(true);
  render(<PhoneAccessPanel client={client} />);
  expect((await screen.findByRole("alert")).textContent).toContain("anyone signed in to your Tailscale network");   // the warning stays
  const byHand = screen.getByText("Do it by hand instead").closest("details")!;
  expect(byHand.open).toBe(false);
  expect(byHand.textContent).toContain(command);                 // still there for those who want it
  expect(screen.getByText("On the phone: install Tailscale.").closest("details")).toBeNull();
  expect(screen.queryByText(/Ready: your phone can reach this PC/)).toBeNull();     // not ready while that is open
  fireEvent.click(screen.getByRole("button", { name: "Let in only my account" }));
  await waitFor(() => expect(change).toHaveBeenCalledWith(false));
  expect(String(ask.mock.calls.at(-1)![0])).toContain("Let in only your own Tailscale account?");   // not "installs Tailscale"
});

it("in the two-step flow hides only the line about the phone, and never says Ready while something is left on this PC", async () => {
  const base = { installed: true, running: true, certificates: true, serving: true, address: "https://my-pc.example.ts.net" };
  const panel = (access: RemoteAccess) => render(<PhoneAccessPanel step="Step 1"
    client={{ remoteAccess: async () => access, phoneAccessSetup: async () => idle } as unknown as JarvisClient} />);
  // an older server: no flag, so the command line must still be shown
  panel({ ...base, next: ["Let only your own login in: powershell ...", "On the phone: install Tailscale."] });
  expect(await screen.findByText(/Let only your own login in/)).toBeTruthy();
  expect(screen.getByText("On the phone: install Tailscale.")).toBeTruthy();
  expect(screen.queryByText(/Ready: your phone can reach this PC/)).toBeNull();
  cleanup();
  panel({ ...base, next: ["On the phone: install Tailscale."] });
  expect(await screen.findByText(/Ready: your phone can reach this PC/)).toBeTruthy();
  expect(screen.queryByText("On the phone: install Tailscale.")).toBeNull();
  cleanup();
  panel({ ...base, next: ["On the phone: install Tailscale."], other_login: "old@example.com" });
  expect((await screen.findByRole("alert")).textContent).toContain("old@example.com");
  expect(screen.queryByText(/Ready: your phone can reach this PC/)).toBeNull();
});

it("folds away only the login command: a missing certificate stays in view and is not called Ready", async () => {
  const client = { remoteAccess: async () => ({ installed: true, running: true, certificates: false, serving: true,
    address: "https://my-pc.example.ts.net", open_to_tailnet: true,
    next: ["Turn on HTTPS Certificates.", "Let only your own login in: powershell ...", "On the phone: install Tailscale."] }),
    phoneAccessSetup: async () => idle } as unknown as JarvisClient;
  render(<PhoneAccessPanel step="Step 1" client={client} />);
  expect((await screen.findByText("Turn on HTTPS Certificates.")).closest("details")).toBeNull();
  expect(screen.getByText("Do it by hand instead").closest("details")!.textContent).toContain("Let only your own login in");
  expect(screen.queryByText(/Ready: your phone can reach this PC/)).toBeNull();
});
