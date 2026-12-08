// The one place for the desktop app's user-facing names (IRIS program P1a). The name is NOT final and not legally
// cleared (docs/branding/NAME_AVAILABILITY.md): change it here, in jarvis_core/branding.py and in the Android
// Branding.kt / branding.xml, and nowhere else. Prompts and spoken text (P2a) take the name from here too.
//   assistant = what people see and hear day to day (window titles, headers, notifications, onboarding, help).
//   product   = the formal product name, only for About, installer text, store, repository and website titles.
// The wake phrase is "Hey Iris" (owner decision 2026-12-08); there is no "Hey Jarvis" any more.
export const BRAND = {
  product: "IRIS Local",
  assistant: "Iris",
  // The name in Tamil script (Tamil sample phrases and spoken lines); not reviewed by a native speaker yet.
  assistantTamil: "ஐரிஸ்",
  legacyName: "Jarvis",
  tagline: "Your devices. Your intelligence. Your control.",
  taglineAlt: "Personal intelligence, beautifully connected.",
  wakePhrase: "Hey Iris",
  desktopApp: "Iris Desktop",
  mobileApp: "Iris Mobile for Android",
  live: "Iris Live",
  setup: "Iris Setup",
  help: "Iris Help",
} as const;

// Internal identifiers that must never follow the display name (installed copies, saved data and signed updates
// depend on them). Documentation and tests only: nothing reads this at runtime; branding.test.ts compares it with
// the real files.
export const COMPAT = {
  storagePrefix: "jarvis.",
  tauriProductName: "Iris",
  tauriIdentifier: "local.jarvis.desktop",
} as const;
