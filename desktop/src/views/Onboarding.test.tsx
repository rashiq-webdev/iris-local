// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { SetupOptions } from "../setup";
import Onboarding from "./Onboarding";
import { BRAND } from "../branding";

afterEach(cleanup);

const missing = [{ label: `${BRAND.assistant} is running on this PC`, ok: false, detail: "not answering" }];
const gpuCheckbox = { name: "Use the NVIDIA graphics card for voice (about 2.2 GB more)" };
const gpuDownload = "NVIDIA graphics libraries for faster voice (CUDA 12 and cuDNN 9, about 2.2 GB on disk), from pypi.org (NVIDIA's own packages)";
const ollamaCheckbox = { name: "Also install Ollama (the local AI runtime, about 1.95 GB)" };
const ollamaDownload = "Ollama, the local AI runtime (about 1.95 GB; its installer runs only if it is signed by Ollama Inc.), from ollama.com";

it("offers setup, with what it downloads and from where, only when nothing is installed", async () => {
  let finish: () => void = () => {};
  const onSetup = vi.fn((onLine: (line: string) => void, _options: SetupOptions) => {
    onLine("== Creating the Python environment");
    return new Promise<void>((resolve) => { finish = resolve; });
  });
  const onRetry = vi.fn();
  render(<Onboarding checks={missing} onRetry={onRetry}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false }} onSetup={onSetup} />);
  const voice = screen.getByRole("checkbox", { name: "Also set up voice (about 1.2 GB more)" });
  expect(screen.getByText(/from pypi\.org/)).toBeTruthy();
  expect(voice).toHaveProperty("checked", false);
  expect(screen.queryByText(/^Voice: speech recognition/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` }));
  expect(onSetup).toHaveBeenCalledWith(expect.any(Function), { speech: false, gpu: false, ollama: false });
  expect(await screen.findByText("== Creating the Python environment")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Setting up…" })).toHaveProperty("disabled", true);
  expect(voice).toHaveProperty("disabled", true);
  await act(async () => finish());
  expect(onRetry).toHaveBeenCalled();
});

it("hides the Ollama option when Ollama is already installed", () => {
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: true }}
    onSetup={vi.fn()} />);
  expect(screen.queryByRole("checkbox", ollamaCheckbox)).toBeNull();
  expect(screen.queryByText(ollamaDownload)).toBeNull();
  expect(screen.getByText(/Ollama is already on this PC: choose a model in AI Hub > Brains after setup\./)).toBeTruthy();
});

it("shows the Ollama download and requests installation independently of voice", async () => {
  let finish: () => void = () => {};
  const onSetup = vi.fn((_onLine: (line: string) => void, _options: SetupOptions) =>
    new Promise<void>((resolve) => { finish = resolve; }));
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false }}
    onSetup={onSetup} />);
  const ollama = screen.getByRole("checkbox", ollamaCheckbox);
  expect(ollama).toHaveProperty("checked", false);
  expect(screen.queryByText(ollamaDownload)).toBeNull();
  fireEvent.click(ollama);
  expect(screen.getByText(ollamaDownload)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` }));
  expect(onSetup).toHaveBeenCalledWith(expect.any(Function), { speech: false, gpu: false, ollama: true });
  expect(ollama).toHaveProperty("disabled", true);
  await act(async () => finish());
});

it("shows the voice download and requests speech setup when voice is selected", async () => {
  const onSetup = vi.fn(async (_onLine: (line: string) => void, _options: SetupOptions) => {});
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false }} onSetup={onSetup} />);
  const voice = screen.getByRole("checkbox", { name: "Also set up voice (about 1.2 GB more)" });
  fireEvent.click(voice);
  expect(screen.queryByRole("checkbox", gpuCheckbox)).toBeNull();
  expect(screen.queryByText(gpuDownload)).toBeNull();
  expect(screen.getByText(/^Voice: speech recognition.*from pypi\.org, huggingface\.co and github\.com/)).toBeTruthy();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` })); });
  expect(onSetup).toHaveBeenCalledWith(expect.any(Function), { speech: true, gpu: false, ollama: false });
});

it("offers NVIDIA voice after voice is selected and includes its download when selected", async () => {
  let finish: () => void = () => {};
  const onSetup = vi.fn((_onLine: (line: string) => void, _options: SetupOptions) =>
    new Promise<void>((resolve) => { finish = resolve; }));
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: true, ollama_installed: false }} onSetup={onSetup} />);

  expect(screen.queryByRole("checkbox", gpuCheckbox)).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "Also set up voice (about 1.2 GB more)" }));
  const gpu = screen.getByRole("checkbox", gpuCheckbox);
  expect(gpu).toHaveProperty("checked", false);
  expect(screen.queryByText(gpuDownload)).toBeNull();

  fireEvent.click(gpu);
  expect(screen.getByText(gpuDownload)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` }));
  expect(onSetup).toHaveBeenCalledWith(expect.any(Function), { speech: true, gpu: true, ollama: false });
  expect(gpu).toHaveProperty("disabled", true);
  await act(async () => finish());
});

it("clears the NVIDIA option when voice is unticked", async () => {
  const onSetup = vi.fn(async (_onLine: (line: string) => void, _options: SetupOptions) => {});
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: true, ollama_installed: false }} onSetup={onSetup} />);
  const voice = screen.getByRole("checkbox", { name: "Also set up voice (about 1.2 GB more)" });

  fireEvent.click(voice);
  fireEvent.click(screen.getByRole("checkbox", gpuCheckbox));
  fireEvent.click(voice);
  expect(screen.queryByRole("checkbox", gpuCheckbox)).toBeNull();
  expect(screen.queryByText(gpuDownload)).toBeNull();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` })); });
  expect(onSetup).toHaveBeenCalledWith(expect.any(Function), { speech: false, gpu: false, ollama: false });

  fireEvent.click(voice);
  expect(screen.getByRole("checkbox", gpuCheckbox)).toHaveProperty("checked", false);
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

it("shows the installer's reason when setup fails", async () => {
  const onSetup = vi.fn(async () => { throw new Error(`${BRAND.assistant} needs Python 3.11.`); });
  render(<Onboarding checks={missing} onRetry={vi.fn()}
    setup={{ installed: false, other_setup: false, available: true, nvidia: false, ollama_installed: false }} onSetup={onSetup} />);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: `Set up ${BRAND.assistant}` })); });
  expect(screen.getByText(`${BRAND.assistant} needs Python 3.11.`).className).toBe("error");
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
