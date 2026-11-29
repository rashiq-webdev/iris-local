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
    text: "Chat and give tasks to an AI that runs on your own PC with Ollama. Nothing leaves your machine unless you turn a cloud brain on.", evidence: ["Fast brain: Ollama (qwen3.5:9b)"] },
  { area: "Intelligence", state: "verified", title: "Voice assistant",
    text: "Talk to Jarvis on the PC or say “Hey Jarvis” to your phone. English is verified; Tamil is supported and still being tuned.", evidence: ["Voice: English", "Phone wake word (\"Hey Jarvis\")"] },
  { area: "Intelligence", state: "verified", title: "Asks before it acts",
    text: "Anything consequential waits for your approval: a click, or a spoken yes in a live call.", evidence: ["Tools (~81) behind the permission broker", "Desktop Live call + spoken approvals"] },
  { area: "Intelligence", state: "experimental", title: "Deep brain (Colibri)",
    text: "An optional engine for very large models on your own hardware. Benchmarked, off by default: slower than the everyday brain.", evidence: ["Deep brain: Colibri"] },
  { area: "Connect", state: "verified", title: "Your PC on your phone",
    text: "See and control your Windows PC from your Android phone over Tailscale: tap to click, two fingers to scroll, type on the PC.", evidence: ["C3 Remote desktop (H.264)"] },
  { area: "Connect", state: "experimental", title: "Trackpad mode",
    text: "Use the phone like a laptop trackpad for the PC's pointer, with click buttons, drag and a scroll strip. New; being tested.", evidence: ["Phone → PC trackpad mode, drag"] },
  { area: "Privacy", state: "verified", title: "Privacy Mode",
    text: "Your PC's screens go dark while you work on it remotely, using a signed virtual display driver — not a black overlay. Locks Windows when it ends.", evidence: ["C4 Privacy Mode"] },
  { area: "Connect", state: "verified", title: "Files between devices",
    text: "Upload, download and manage files in folders you choose to share, with resumable transfers.", evidence: ["C5 Files and transfers"] },
  { area: "Connect", state: "verified", title: "Phone screen on your PC",
    text: "Mirror your Android screen to Jarvis on Windows, and control it with the PC's mouse when you allow it.", evidence: ["C8 Phone screen on the PC"] },
  { area: "Connect", state: "verified", title: "Notifications and continuity",
    text: "See your phone's notifications on the PC, send links and text to the phone, and ring it to find it.", evidence: ["C6 Notifications on the PC", "C9 Continuity"] },
  { area: "Connect", state: "experimental", title: "Clipboard and calls",
    text: "A shared clipboard and answering or placing calls from the PC. Built and tested, being verified on more phones.", evidence: ["C7 Clipboard", "C10 Calls and replies"] },
  { area: "Productivity", state: "experimental", title: "Developer tools",
    text: "Watch and answer Claude Code and Codex sessions, run tasks, and keep an eye on your projects.", evidence: ["Autonomous tasks, retries"] },
  { area: "Connect", state: "coming", title: "Keyboard and mouse sharing, extended display",
    text: "Use your PC's keyboard and mouse on your phone, and a tablet as a second screen.", evidence: ["C11 Keyboard/mouse sharing", "C12 Screen extension"] },
];
