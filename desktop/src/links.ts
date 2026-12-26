// Links to web pages: the app's window drops them silently, so a click opens the person's own browser through the Rust side
// (src-tauri/src/links.rs, which only takes https pages on the sites the app links to).

export const MICROPHONE_SETTINGS = "ms-settings:privacy-microphone";

/** Microsoft's own download of its Visual C++ runtime. */
export const VOICE_RUNTIME = "https://aka.ms/vs/17/release/vc_redist.x64.exe";

/** True when the page was opened (false outside the desktop app, or when it was refused). */
export async function openLink(link: string): Promise<boolean> {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("open_link", { link: link.replace(/^http:\/\//, "https://") });
    return true;
  } catch {
    return false;
  }
}

/** Every `target="_blank"` link in the app opens in the browser. */
export function handleLinks(page: Document = document): void {
  page.addEventListener("click", (event) => {
    const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[target="_blank"]') : null;
    if (!link) return;
    event.preventDefault();
    void openLink(link.href);
  });
}
