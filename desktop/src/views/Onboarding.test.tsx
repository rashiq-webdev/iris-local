// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { minutesLeft, parseProgress, systemName, type SetupOptions } from "../setup";
import Onboarding from "./Onboarding";
import { BRAND } from "../branding";

afterEach(cleanup);

const missing = [{ label: `${BRAND.assistant} is running on this PC`, ok: false, detail: "not answering" }];
const pc = { installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false };
const voice = { name: "Voice" }, card = { name: "Faster voice on your NVIDIA card" }, ai = { name: "Local AI engine (Ollama)" };
const start = () => fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` }));

/** A set-up that runs until the test ends it. */
function running() {
  const run = { line: (_line: string) => {}, finish: () => {}, options: null as SetupOptions | null };
  const onSetup = (onLine: (line: string) => void, options: SetupOptions) => {
    run.line = onLine;
    run.options = options;
    return new Promise<void>((resolve) => { run.finish = resolve; });
  };
  return { run, onSetup };
}

it("offers voice and the local AI ticked, with the total size and where everything comes from", () => {
  const { run, onSetup } = running();
  render(<Onboarding checks={missing} onRetry={vi.fn()} setup={pc} onSetup={onSetup} />);
  expect(screen.getByRole("checkbox", voice)).toHaveProperty("checked", true);
  expect(screen.getByRole("checkbox", ai)).toHaveProperty("checked", true);
  expect(screen.queryByRole("checkbox", card)).toBeNull();
  expect(screen.getByText(/Total: about 3\.7 GB/)).toBeTruthy();
  expect(screen.getByText(/^Voice: speech recognition.*from pypi\.org, huggingface\.co and github\.com/)).toBeTruthy();
  expect(screen.getByText(/^Ollama, the local AI runtime.*from ollama\.com/)).toBeTruthy();
  start();
  expect(run.options).toEqual({ speech: true, gpu: false, ollama: true });
});

it("downloads only what is left ticked", () => {
  const { run, onSetup } = running();
  render(<Onboarding checks={missing} onRetry={vi.fn()} setup={pc} onSetup={onSetup} />);
  fireEvent.click(screen.getByRole("checkbox", voice));
  fireEvent.click(screen.getByRole("checkbox", ai));
  expect(screen.getByText(/Total: about 0\.6 GB/)).toBeTruthy();
  expect(screen.queryByText(/^Voice: speech recognition/)).toBeNull();
  expect(screen.queryByText(/^Ollama, the local AI runtime/)).toBeNull();
  start();
  expect(run.options).toEqual({ speech: false, gpu: false, ollama: false });
});

it("shows the real percentage, each part and the log while it runs, then carries on", async () => {
  const { run, onSetup } = running();
  const onRetry = vi.fn();
  render(<Onboarding checks={missing} onRetry={onRetry} setup={pc} onSetup={onSetup} />);
  start();
  await act(async () => { run.line("== Installing Iris's packages"); run.line("@@ 43 python=100 iris=60 voice=20 ai=0 start=0"); });
  const bar = screen.getByRole("progressbar", { name: "Setup progress" });
  expect(bar.getAttribute("aria-valuenow")).toBe("43");
  expect(screen.getByText("43%")).toBeTruthy();
  expect(screen.getByText("Python").closest("li")!.textContent).toContain("Done");
  expect(screen.getByText("Voice").closest("li")!.textContent).toContain("20%");
  expect(screen.getByText("Local AI engine").closest("li")!.textContent).toContain("Waiting");
  expect(screen.getByText("== Installing Iris's packages")).toBeTruthy();
  expect(screen.queryByText(/@@/)).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  await act(async () => run.finish());
  expect(onRetry).toHaveBeenCalled();
});

it("does not offer Ollama when it is already installed", () => {
  const { run, onSetup } = running();
  render(<Onboarding checks={missing} onRetry={vi.fn()} setup={{ ...pc, ollama_installed: true }} onSetup={onSetup} />);
  expect(screen.queryByRole("checkbox", ai)).toBeNull();
  expect(screen.getByText(/Ollama is already on this PC/)).toBeTruthy();
  start();
  expect(run.options).toEqual({ speech: true, gpu: false, ollama: false });
});

it("offers the NVIDIA download unticked, only with voice, and clears it when voice is unticked", () => {
  const { run, onSetup } = running();
  render(<Onboarding checks={missing} onRetry={vi.fn()} setup={{ ...pc, nvidia: true }} onSetup={onSetup} />);
  expect(screen.getByRole("checkbox", card)).toHaveProperty("checked", false);
  fireEvent.click(screen.getByRole("checkbox", card));
  expect(screen.getByText(/^NVIDIA graphics libraries/)).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", voice));
  expect(screen.queryByRole("checkbox", card)).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", voice));
  expect(screen.getByRole("checkbox", card)).toHaveProperty("checked", false);
  fireEvent.click(screen.getByRole("checkbox", card));
  start();
  expect(run.options).toEqual({ speech: true, gpu: true, ollama: true });
});

it("reads only the installer's progress lines", () => {
  expect(parseProgress("@@ 7 python=52 start=0")).toEqual({ percent: 7, parts: [{ part: "python", percent: 52 }, { part: "start", percent: 0 }] });
  for (const line of ["== Copying Iris", "@@ x", "@@ 7 other=1", " + yarl==1.25.1"]) expect(parseProgress(line)).toBeNull();
});

it("estimates the time left from the pace, and says nothing too early", () => {
  expect(minutesLeft({ at: 0, percent: 0 }, { at: 3000, percent: 20 })).toBe("");
  expect(minutesLeft({ at: 0, percent: 0 }, { at: 60000, percent: 20 })).toBe("About 4 minutes left");
  expect(minutesLeft({ at: 0, percent: 40 }, { at: 60000, percent: 90 })).toBe("About a minute left");
});

it("never offers setup over an existing or hand-made setup, or without the bundled files", () => {
  for (const setup of [
    { installed: true, other_setup: false, available: true, nvidia: false, ollama_installed: false },
    { installed: false, other_setup: true, available: true, nvidia: false, ollama_installed: false },
    { installed: false, other_setup: false, available: false, nvidia: false, ollama_installed: false },
  ]) {
    render(<Onboarding checks={missing} onRetry={vi.fn()} setup={setup} onSetup={vi.fn()} />);
    expect(screen.queryByRole("button", { name: `Set up ${BRAND.assistant}` })).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    cleanup();
  }
});

it("repairs an Iris that is set up but doesn't answer, and says why when that fails too", async () => {
  const onRetry = vi.fn();
  const onSetup = vi.fn<(onLine: (line: string) => void, options: SetupOptions) => Promise<void>>(async () => undefined);
  const page = () => render(<Onboarding checks={missing} onRetry={onRetry} setup={{ ...pc, installed: true, voice_installed: true, ollama_installed: true }} onSetup={onSetup} />);
  page();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Repair ${BRAND.assistant}` })); });
  expect(onSetup.mock.calls[0]![1]).toEqual({ speech: false, gpu: false, ollama: false });
  expect(onRetry).toHaveBeenCalled();
  cleanup();
  page();
  onSetup.mockRejectedValueOnce(new Error("The disk is full."));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Repair ${BRAND.assistant}` })); });
  expect(screen.getByRole("alert").textContent).toContain("The disk is full.");
  expect(screen.getAllByRole("button", { name: "Try again" })).toHaveLength(2);
});

it("shows the installer's reason when setup fails", async () => {
  const onSetup = vi.fn(async () => { throw new Error(`${BRAND.assistant} needs Python 3.11.`); });
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false }} onSetup={onSetup} />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` })); });
  expect(screen.getByRole("alert").textContent).toBe(`Setup stopped at 0%${BRAND.assistant} needs Python 3.11.`);
  expect(screen.getByRole("button", { name: "Set up again" })).toBeTruthy();
});

it("on a Mac shows the Mac's own command and no Windows or Linux words", () => {
  const onRetry = vi.fn();
  render(<Onboarding checks={missing} onRetry={onRetry}
    setup={{ installed: false, other_setup: false, available: false, nvidia: false, ollama_installed: false, platform: "macos" }}
    onSetup={vi.fn()} />);
  expect(screen.getByText("bash scripts/macos/install.sh")).toBeTruthy();
  expect(screen.queryByText(/PowerShell|Windows|systemctl|\.local\/share/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "I ran it, check again" }));
  expect(onRetry).toHaveBeenCalled();
});

it("names the system from the browser's own words", () => {
  const agent = vi.spyOn(navigator, "userAgent", "get");
  for (const [text, name] of [["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15", "Mac"],
    ["Mozilla/5.0 (X11; Linux x86_64)", "Linux"], ["Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Windows"]] as const) {
    agent.mockReturnValue(text);
    expect(systemName()).toBe(name);
  }
  agent.mockRestore();
});

it("on Linux shows the install.sh instructions instead of the Windows setup", () => {
  const onSetup = vi.fn();
  const onRetry = vi.fn();
  render(<Onboarding checks={missing} onRetry={onRetry}
    setup={{ installed: false, other_setup: false, available: false, nvidia: false, ollama_installed: false, platform: "linux" }}
    onSetup={onSetup} />);
  expect(screen.getByText("bash install.sh")).toBeTruthy();
  expect(screen.queryByRole("button", { name: `Set up ${BRAND.assistant}` })).toBeNull();
  expect(screen.queryByText(/PowerShell|Windows/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "I ran it, check again" }));
  expect(onRetry).toHaveBeenCalled();
  expect(onSetup).not.toHaveBeenCalled();
});
