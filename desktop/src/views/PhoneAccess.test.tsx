// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { JarvisClient } from "../api";
import type { RemoteAccess } from "../types";
import { PhoneAccessPanel } from "./Devices";
import { BRAND } from "../branding";

afterEach(cleanup);

function renderPanel(access: RemoteAccess) {
  const client = { remoteAccess: async () => access } as unknown as JarvisClient;
  render(<PhoneAccessPanel client={client} />);
}

it(`shows this PC's address when ${BRAND.assistant} is on the user's tailnet`, async () => {
  renderPanel({ installed: true, running: true, certificates: true, serving: true,
    address: "https://my-pc.example-tailnet.ts.net", next: ["On the phone: install Tailscale."] });
  expect((await screen.findByLabelText("This PC's address")).textContent).toBe("https://my-pc.example-tailnet.ts.net");
  expect(screen.getByRole("button", { name: "Copy" })).toBeTruthy();
});

it("shows the steps and no address when Tailscale isn't set up", async () => {
  renderPanel({ installed: false, running: false, certificates: false, serving: false, address: "",
    next: ["Install Tailscale on this PC."] });
  expect(await screen.findByText(/Tailscale isn't installed on this PC/)).toBeTruthy();
  expect(screen.getByText("Install Tailscale on this PC.")).toBeTruthy();
  expect(screen.queryByLabelText("This PC's address")).toBeNull();
});
