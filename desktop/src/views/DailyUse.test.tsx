// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JarvisClient } from "../api";
import type { Status } from "../types";
import ModelChoice from "./ModelChoice";
import Overview from "./Overview";
import { BRAND } from "../branding";

afterEach(cleanup);

const status = { busy: false, request: "", steps: [], pending: null, paused: false, mode: "assistant" } as Status;
const client = () => ({
  connectDevices: vi.fn(async () => ({ devices: [] })), keys: vi.fn(async () => ({ keys: [{ stored: true }] })),
}) as unknown as JarvisClient;

it("puts a waiting approval before the quick actions on Home", () => {
  render(<Overview client={client()} status={{ ...status, pending: { id: "p1", summary: "Open Notepad" } }} />);
  const approval = screen.getByRole("heading", { name: `${BRAND.assistant} is asking first` });
  const quick = screen.getByRole("heading", { name: "Quick actions" });
  expect(approval.compareDocumentPosition(quick) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("button", { name: "Allow once" })).toBeTruthy();
});

it("shows the coding sessions card on Home only when there is a session", () => {
  const { rerender } = render(<Overview client={client()} status={status} />);
  expect(screen.queryByRole("heading", { name: "Claude Code" })).toBeNull();
  rerender(<Overview client={client()} status={{ ...status, claude_code: [{ session_id: "abcdef123456", state: "idle" }] } as Status} />);
  expect(screen.getByRole("heading", { name: "Claude Code" })).toBeTruthy();
});

it("says what to do next when no AI model is installed", async () => {
  const api = new JarvisClient();
  vi.spyOn(api, "request").mockImplementation(async () => ({ selected: "", options: [] }));
  render(<ModelChoice client={api} models={null} onLoad={vi.fn()} />);
  await waitFor(() => expect(screen.getByText(/No AI model is installed yet\. Open the Explore models tab above/)).toBeTruthy());
});
