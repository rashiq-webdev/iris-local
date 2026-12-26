// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { JarvisClient } from "../api";
import type { SecurityReport } from "../types";
import Security, { plainAudit } from "./Security";

afterEach(cleanup);

const audit: SecurityReport["audit"] = [
  { time: "2026-01-02T12:11:24+05:30", kind: "direct_action", outcome: "allowed", details: { action: "onboarding.status", channel: "desktop", device: "" } },
  { time: "2026-01-02T12:11:11+05:30", kind: "connect_cam", outcome: "refused", details: { device: "phone-1", why: "switch is off" } },
];
const report = {
  mode: "assistant", paused: false, grants: ["open_apps"], voice_lock: { lock: false, enrolled: false, clips: 0 }, devices: 0,
  auto_sign_in: false, cloud: { on: false, scope: "safe" }, mcp_servers: {}, skills: {}, audit,
} as unknown as SecurityReport;

it("says an audit record in plain words and drops no field that has a value", () => {
  expect(plainAudit(audit[0])).toEqual({ label: "Request from an app", tone: "good", text: "allowed · onboarding status · from the app on this PC" });
  const refused = plainAudit(audit[1]);
  expect(refused.tone).toBe("bad");
  expect(refused.text).toBe("refused · device: phone-1 · why: switch is off");
  expect(plainAudit({ time: "", kind: "voice_lock", outcome: "desktop_enrolled", details: {} }).text).toBe("desktop enrolled");
});

it("shows every record in plain words, and the raw record on request", async () => {
  render(<Security client={{ security: async () => report } as unknown as JarvisClient} />);
  expect((await screen.findByLabelText("Recent activity")).querySelectorAll("li")).toHaveLength(2);
  expect(screen.getByText(/onboarding status · from the app on this PC/)).toBeTruthy();
  expect(screen.queryByText("direct_action")).toBeNull();
  expect(screen.getByText("open apps")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show technical details" }));
  expect(screen.getByText("direct_action")).toBeTruthy();
  expect(screen.getByText(/action: onboarding.status, channel: desktop/)).toBeTruthy();
  expect(screen.getByLabelText("Recent activity").querySelectorAll("li")).toHaveLength(2);
});
