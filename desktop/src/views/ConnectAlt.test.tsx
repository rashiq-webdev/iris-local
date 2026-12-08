// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { JarvisClient } from "../api";
import type { AltStatus, PhoneAddresses } from "../types";
import { OtherWaysPanel, PhoneAddressesPanel } from "./ConnectAlt";

vi.mock("../ui/ask", () => ({ confirmAsk: vi.fn(async () => true), promptAsk: vi.fn() }));

afterEach(cleanup);

const STATUS: AltStatus = {
  methods: [
    { id: "tailscale", label: "Tailscale", recommended: true, summary: "", ready: false },
    { id: "wireguard", label: "WireGuard + DuckDNS", recommended: false, summary: "", ready: false },
  ],
  duckdns: { subdomain: "my-home", endpoint: "my-home.duckdns.org", token_stored: true, updater: false, last_update: null },
  wireguard: { installed: true, generated: false, tunnel: "iris-phone", conf_path: "C:\\data\\iris-phone.conf", service: "missing", port: 51820, generated_at: "" },
  router: { lan_ip: "192.168.1.20", port: 51820, protocol: "UDP", text: "Forward UDP port 51820 to this PC (192.168.1.20)." },
  iris_app: { vpn_listener_running: false, vpn_domain: "" },
};

const CERT = { domain: "irisconnect.duckdns.org", present: true, expires: "2027-02-07", days_left: 62, due: false, problem: "", renew_days: 30,
  token_stored: true, lego_found: true, last: { at: "2026-12-07T10:00:00", ok: true, code: "not_due", message: "Nothing was renewed." } };

it("shows the certificate name, days left and last renewal result", async () => {
  render(<OtherWaysPanel client={{ altStatus: async () => ({ ...STATUS, certificate: CERT }) } as unknown as JarvisClient} />);
  const line = await screen.findByRole("status", { name: "Certificate renewal" });
  expect(line.textContent).toContain("irisconnect.duckdns.org");
  expect(line.textContent).toContain("62 days left");
  expect(line.textContent).toContain("Nothing was renewed.");
  expect(line.textContent).not.toContain("Token not stored");
});

it("says plainly when the DuckDNS token is not stored", async () => {
  render(<OtherWaysPanel client={{ altStatus: async () => ({ ...STATUS, certificate: { ...CERT, token_stored: false, last: null } }) } as unknown as JarvisClient} />);
  const line = await screen.findByRole("status", { name: "Certificate renewal" });
  expect(line.textContent).toContain("Token not stored");
  expect(line.textContent).toContain("never");
});

function client(extra: Record<string, unknown> = {}) {
  return { altStatus: async () => STATUS, ...extra } as unknown as JarvisClient;
}

it("recommends Tailscale and starts there", async () => {
  render(<OtherWaysPanel client={client()} />);
  const tailscale = screen.getByRole("radio", { name: /^Tailscale/ }) as HTMLInputElement;
  expect(tailscale.checked).toBe(true);
  expect(screen.getByText("Recommended")).toBeTruthy();
  expect(screen.getByText("Advanced")).toBeTruthy();
  expect(screen.queryByText(/Make the tunnel keys/)).toBeNull();
});

it("walks through WireGuard: steps, router instruction, and the phone config only as a QR with no copy button", async () => {
  const altGenerate = vi.fn(async () => ({ ok: true, phone_config: "[Interface]\nPrivateKey = SENTINEL", qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'/>",
    server_conf_path: "x", tunnel: "iris-phone", port: 51820, note: "" }));
  render(<OtherWaysPanel client={client({ altGenerate })} />);
  fireEvent.click(screen.getByRole("radio", { name: /^WireGuard/ }));
  expect(await screen.findByText(/Forward UDP port 51820/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Copy this PC's home network address" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Make keys" }));
  expect(await screen.findByAltText("WireGuard phone config QR code")).toBeTruthy();
  expect(altGenerate).toHaveBeenCalledWith(51820);
  expect(screen.queryByRole("button", { name: /copy.*phone|copy.*config/i })).toBeNull();
  expect(screen.queryByText(/SENTINEL/)).toBeNull();                       // text hidden until asked
  fireEvent.click(screen.getByRole("button", { name: "Show as text" }));
  expect((screen.getByLabelText("Phone WireGuard config") as HTMLTextAreaElement).value).toContain("SENTINEL");
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByAltText("WireGuard phone config QR code")).toBeNull();
  expect(screen.queryByLabelText("Phone WireGuard config")).toBeNull();
});

it("never shows a stored token and clears the field after saving", async () => {
  const altDuckdns = vi.fn(async () => ({ ok: true, subdomain: "my-home", token_stored: true, updater: false }));
  render(<OtherWaysPanel client={client({ altDuckdns })} />);
  fireEvent.click(screen.getByRole("radio", { name: /^WireGuard/ }));
  const field = await screen.findByLabelText(/^Token/) as HTMLInputElement;
  expect(field.type).toBe("password");
  fireEvent.change(field, { target: { value: "sentinel-token-0000" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(field.value).toBe(""));
  expect(altDuckdns).toHaveBeenCalledWith({ subdomain: "my-home", token: "sentinel-token-0000" });
});

it("shows the diagnostics with words, fix hints and what can't be verified", async () => {
  const altCheck = vi.fn(async () => ({ checked_at: "", name: "my-home.duckdns.org", public_ip: "198.51.100.7", verified: [],
    not_verified: ["Whether your router forwards UDP port 51820 to this PC."],
    rows: [{ id: "record", label: "DuckDNS name", state: "fail" as const, detail: "points at the wrong address.", fix: "Press Update now." }] }));
  render(<OtherWaysPanel client={client({ altCheck })} />);
  fireEvent.click(screen.getByRole("radio", { name: /^WireGuard/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Check" }));
  expect(await screen.findByText("Not working")).toBeTruthy();
  expect(screen.getByText(/What to do: Press Update now/)).toBeTruthy();
  expect(screen.getByText(/router forwards UDP port 51820/)).toBeTruthy();
});

const LIST: PhoneAddresses = {
  notes: ["A DuckDNS (public) name on its own is not the address to type."],
  addresses: [
    { id: "tailscale", kind: "tailscale", label: "Tailscale (recommended)", address: "https://pc.example-tailnet.ts.net", available: true, phone_entry: "yes", pair_here: "yes", pair_mode: "ca", fingerprint: "", check_code: "", why: "Type this in the app.", qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'/>" },
    { id: "lan:192.168.1.20", kind: "lan", label: "Home Wi-Fi (same network)", address: "https://192.168.1.20:8766", available: true, phone_entry: "yes", pair_here: "yes", pair_mode: "pinned", fingerprint: "AB".repeat(32), check_code: "ABAB-ABAB-ABAB-ABAB-ABAB", why: "Scan the QR.", qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'><g/></svg>" },
    { id: "tunnel", kind: "tunnel", label: "WireGuard tunnel (in-tunnel name)", address: "https://app.duckdns.org", available: true, phone_entry: "after_pairing", pair_here: "no", pair_mode: "", fingerprint: "", check_code: "", why: "Pairing is closed here on purpose.", qr_svg: "" },
    { id: "custom:https://a.example.net", kind: "custom", label: "Added by you", address: "https://a.example.net", available: true, phone_entry: "yes", pair_here: "check", pair_mode: "", fingerprint: "", check_code: "", why: "", qr_svg: "", custom: true },
  ],
};

it("lists every address with Copy, QR only where the phone can use it, and a live check", async () => {
  const checkPhoneAddress = vi.fn(async (id: string) => ({ id, state: "ok" as const, detail: "Iris answers at this address, from this PC." }));
  render(<PhoneAddressesPanel client={{ phoneAddresses: async () => LIST, checkPhoneAddress } as unknown as JarvisClient} />);
  expect(await screen.findByLabelText("Tailscale (recommended) address")).toBeTruthy();
  expect(screen.getByLabelText("Home Wi-Fi (same network) address").textContent).toBe("https://192.168.1.20:8766");
  expect(screen.getAllByRole("button", { name: "QR" })).toHaveLength(2);     // only the entries the phone can pair at have a QR
});

it("says per address whether the phone can pair there, how it trusts the certificate, and the check code", async () => {
  render(<PhoneAddressesPanel client={{ phoneAddresses: async () => LIST } as unknown as JarvisClient} />);
  await screen.findByLabelText("Tailscale (recommended) address");
  expect(screen.getAllByText("Pair here: yes")).toHaveLength(2);
  expect(screen.getByText("Pair here: no")).toBeTruthy();                     // the tunnel name: pairing is closed on purpose
  expect(screen.getByText("Pair here: press Check")).toBeTruthy();            // a custom address only learns it from Check
  expect(screen.getByText(/this PC's own certificate, pinned by its fingerprint/)).toBeTruthy();
  expect(screen.getByText("ABAB-ABAB-ABAB-ABAB-ABAB")).toBeTruthy();
});

it("a custom address gets its Pair here answer and QR from Check", async () => {
  const checkPhoneAddress = vi.fn(async (id: string) => ({ id, state: "ok" as const, detail: "Iris answers here with this PC's own certificate.",
    pair_here: "yes" as const, pair_mode: "pinned" as const, fingerprint: "CD".repeat(32), check_code: "CDCD-CDCD-CDCD-CDCD-CDCD", qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'><g/></svg>" }));
  render(<PhoneAddressesPanel client={{ phoneAddresses: async () => LIST, checkPhoneAddress } as unknown as JarvisClient} />);
  await screen.findByLabelText("Tailscale (recommended) address");
  expect(screen.getAllByRole("button", { name: "QR" })).toHaveLength(2);
  fireEvent.click(screen.getAllByRole("button", { name: "Check" })[3]);
  expect(await screen.findByText("CDCD-CDCD-CDCD-CDCD-CDCD")).toBeTruthy();
  expect(screen.getAllByText("Pair here: yes")).toHaveLength(3);
  expect(screen.getAllByRole("button", { name: "QR" })).toHaveLength(3);
});

it("checks one address and adds and removes custom ones", async () => {
  const checkPhoneAddress = vi.fn(async (id: string) => ({ id, state: "warn" as const, detail: "certificate isn't valid for this name" }));
  const customPhoneAddress = vi.fn(async () => ({ ok: true, address: "https://b.example.net" }));
  render(<PhoneAddressesPanel client={{ phoneAddresses: async () => LIST, checkPhoneAddress, customPhoneAddress } as unknown as JarvisClient} />);
  await screen.findByLabelText("Tailscale (recommended) address");
  fireEvent.click(screen.getAllByRole("button", { name: "Check" })[0]);
  expect(await screen.findByText(/certificate isn't valid/)).toBeTruthy();
  expect(screen.getByText("Check this")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Add an address"), { target: { value: "b.example.net" } });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  await waitFor(() => expect(customPhoneAddress).toHaveBeenCalledWith("add", "b.example.net"));
  fireEvent.click(screen.getByRole("button", { name: "Remove https://a.example.net" }));
  await waitFor(() => expect(customPhoneAddress).toHaveBeenCalledWith("remove", "https://a.example.net"));
  expect(screen.getByText(/not the address to type/)).toBeTruthy();
});
