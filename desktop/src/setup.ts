import { BRAND } from "./branding";
// Setting Jarvis up on a PC that doesn't have it yet (launch milestone D3): the Rust side's setup_state / run_setup
// (src-tauri/src/setup.rs). Outside Tauri (tests, a plain browser) setup isn't available.

export interface SetupState {
  installed: boolean;
  other_setup: boolean;
  available: boolean;
  nvidia: boolean;
  ollama_installed: boolean;
  outdated?: boolean;
  /** "windows" (the PowerShell setup) or "linux" (install.sh). Missing = an older build = Windows. */
  platform?: "windows" | "linux";
}

/** What `install.sh` setup looks like for a Linux PC: shown instead of the Windows setup (the app can't run it). */
export const LINUX_INSTALL = {
  command: "bash install.sh",
  data: "~/.local/share/iris-local",
  service: "systemctl --user status iris-server",
};

/** True when the page runs on Linux (not Android): used for wording only; the Rust side decides what actually happens. */
export function onLinux(): boolean {
  if (typeof navigator === "undefined") return false;
  return /Linux|X11/i.test(navigator.userAgent) && !/Android/i.test(navigator.userAgent);
}

export async function setupState(): Promise<SetupState | null> {
  if (typeof window === "undefined" || !("__TAURI_INTERNALS__" in window)) return null;  // not inside the desktop app
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<SetupState>("setup_state");
  } catch {
    return null;
  }
}

/** Starts the Iris server through its sign-in task; false when the app can't (not in Tauri, or no task). */
export async function startServer(): Promise<boolean> {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("start_server");
    return true;
  } catch {
    return false;
  }
}

/** Updates the installed server to the version this app ships; `onLine` gets each progress line. */
export async function updateServer(onLine: (line: string) => void): Promise<void> {
  const [{ invoke }, { listen }] = await Promise.all([import("@tauri-apps/api/core"), import("@tauri-apps/api/event")]);
  const stop = await listen<string>("setup-progress", (event) => onLine(event.payload));
  try {
    await invoke("update_server");
  } finally {
    stop();
  }
}

export type SetupOptions = { speech: boolean; gpu: boolean; ollama: boolean };

/** Runs the bundled installer; `onLine` gets each progress line. Resolves when it succeeded, rejects with the reason. */
export async function runSetup(onLine: (line: string) => void, { speech, gpu, ollama }: SetupOptions): Promise<void> {
  const [{ invoke }, { listen }] = await Promise.all([import("@tauri-apps/api/core"), import("@tauri-apps/api/event")]);
  const stop = await listen<string>("setup-progress", (event) => onLine(event.payload));
  try {
    await invoke("run_setup", { speech, gpu, ollama });
  } finally {
    stop();
  }
}

/** What setup downloads, for the consent screen: each item and where it comes from. */
export const DOWNLOADS = [
  { what: `${BRAND.assistant}'s Python packages (about 90, about 550 MB on disk)`, from: "pypi.org" },
  { what: "Python 3.11, only if this PC doesn't have it (you install nothing yourself)", from: "nuget.org (the Python core team's package, checked against a pinned SHA-256 and the Python Software Foundation signature)" },
  {
    what: "Voice: speech recognition, the English voice and the voice lock (about 1.2 GB on disk: packages and models)",
    from: "pypi.org, huggingface.co and github.com (each model checked against its fingerprint)",
    speech: true,
  },
  {
    what: "NVIDIA graphics libraries for faster voice (CUDA 12 and cuDNN 9, about 2.2 GB on disk)",
    from: "pypi.org (NVIDIA's own packages)",
    gpu: true,
  },
  {
    what: "Ollama, the local AI runtime (about 1.95 GB; its installer runs only if it is signed by Ollama Inc.)",
    from: "ollama.com",
    ollama: true,
  },
];
