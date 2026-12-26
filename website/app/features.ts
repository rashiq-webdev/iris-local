/**
 * What the site may say about each feature. The state comes from docs/product/IMPLEMENTATION_STATUS.md and must only
 * be "verified" when the feature ran on real hardware; everything else says what it is.
 */
export type State = "verified" | "experimental" | "coming";

export const STATE_LABEL: Record<State, string> = {
  verified: "Works today",
  experimental: "Experimental",
  coming: "Coming",
};

export interface Feature {
  title: string;
  text: string;
  state: State;
  area: "Intelligence" | "Connect" | "Privacy" | "Productivity";
  evidence: string[];
}

export const FEATURES: Feature[] = [
  { area: "Intelligence", state: "verified", title: "Local AI on your PC",
    text: "Chat and give tasks to an AI that runs on your own PC with Ollama. Cloud brains are off until you turn one on.", evidence: ["Fast brain: Ollama (qwen3.5:9b)"] },
  { area: "Intelligence", state: "verified", title: "Voice assistant",
    text: "Talk to Iris on the PC or say “Hey Iris” (Experimental) to your phone, with the Iris wake model. “Talk to Iris” on the phone now finishes on the words it hears. English is verified; Tamil is supported and still being tuned.", evidence: ["Voice: English", "Phone wake word (Experimental: \"Hey Iris\", needs the Iris wake model)"] },
  { area: "Intelligence", state: "verified", title: "Asks before it acts",
    text: "Anything consequential waits for your approval: a click, or a spoken yes in a live call.", evidence: ["Tools (120, counted at runtime) behind the permission broker", "Desktop Live call + spoken approvals"] },
  { area: "Intelligence", state: "experimental", title: "Deep brain (Colibri)",
    text: "An optional engine for very large models on your own hardware. Benchmarked, off by default: slower than the everyday brain.", evidence: ["Deep brain: Colibri"] },
  { area: "Connect", state: "verified", title: "Your PC on your phone",
    text: "See and control your Windows PC from your Android phone over your own private connection: tap to click, two fingers to scroll, type on the PC.", evidence: ["C3 Remote desktop (H.264)"] },
  { area: "Intelligence", state: "verified", title: "AI Hub: models that fit your PC",
    text: "Iris reads your PC's graphics card, memory and disk, suggests local models that fit, and downloads one only after you confirm. It then measures real speed and memory on your PC.", evidence: ["Measured on an 8 GB RTX 4070 laptop with 32 GB RAM"] },
  { area: "Intelligence", state: "experimental", title: "Free AI provider keys (optional)",
    text: "Add your own keys for providers such as Gemini, OpenRouter, Cerebras, Mistral, Together, DeepSeek, xAI or Fireworks, or one custom https endpoint. Off by default; each provider asks for consent and keys stay in Windows Credential Manager.", evidence: ["Gemini key verified on a phone; other providers covered by automated tests only"] },
  { area: "Intelligence", state: "experimental", title: "Community models and AI Security Lab",
    text: "Optionally try community-modified models (for example abliterated or uncensored fine-tunes) or import your own. They never download or switch on automatically, start chat-only, and get Iris's tools only after Iris's own tests pass and you allow it on your PC. The permission checks stay in Iris, outside the model.", evidence: ["One community model tested on one PC; it failed the checks for tools and stayed chat-only"] },
  { area: "Connect", state: "experimental", title: "Private connection (Tailscale, home Wi-Fi or your own WireGuard VPN)",
    text: "Reach your PC from your phone over Tailscale, or over your home Wi-Fi, or over your own private WireGuard VPN. Home Wi-Fi and the VPN are off by default, and the VPN refuses anything that is not your paired devices.", evidence: ["One phone paired over a WireGuard VPN; Tailscale used daily"] },
  { area: "Connect", state: "experimental", title: "Trackpad mode",
    text: "Use the phone like a laptop trackpad for the PC's pointer, with click buttons, drag and a scroll strip. New; being tested.", evidence: ["Phone → PC trackpad mode, drag"] },
  { area: "Privacy", state: "verified", title: "Privacy Mode",
    text: "Your PC's screens go dark while you work on it remotely, using a signed virtual display driver — not a black overlay. Locks Windows when it ends.", evidence: ["C4 Privacy Mode"] },
  { area: "Connect", state: "verified", title: "Files between devices",
    text: "Upload, download and manage files in folders you choose to share, with resumable transfers.", evidence: ["C5 Files and transfers"] },
  { area: "Connect", state: "verified", title: "Phone screen on your PC",
    text: "Mirror your Android screen to Iris on Windows, and control it with the PC's mouse when you allow it.", evidence: ["C8 Phone screen on the PC"] },
  { area: "Connect", state: "verified", title: "Notifications and continuity",
    text: "See your phone's notifications on the PC, send links and text to the phone, and ring it to find it.", evidence: ["C6 Notifications on the PC", "C9 Continuity"] },
  { area: "Connect", state: "experimental", title: "Clipboard and calls",
    text: "A shared clipboard and answering or placing calls from the PC. Built and tested, being verified on more phones.", evidence: ["C7 Clipboard", "C10 Calls and replies"] },
  { area: "Productivity", state: "experimental", title: "Developer tools",
    text: "Watch and answer Claude Code and Codex sessions, run tasks, and keep an eye on your projects.", evidence: ["Autonomous tasks, retries"] },
  { area: "Connect", state: "coming", title: "Keyboard and mouse sharing, extended display",
    text: "Use your PC's keyboard and mouse on your phone, and a tablet as a second screen.", evidence: ["C11 Keyboard/mouse sharing", "C12 Screen extension"] },
  { area: "Productivity", state: "experimental", title: "Linux PC server (Ubuntu, beta)",
    text: "The PC side runs on Ubuntu 22.04+ (x86_64). Install it from the release tarball or from source and use it in the browser; some features are off on Linux. Tested in WSL Ubuntu only, not on a desktop with a microphone or GPU.", evidence: ["Automated tests in WSL Ubuntu"] },
];
