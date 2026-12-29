// Serious problems found in a published build after its release, by version and platform. Shown next to its download.
export const KNOWN_PROBLEMS: Record<string, { windows?: string; android?: string; linux?: string }> = {
  "2.0.0-beta.5": {
    windows: "A task with several steps can do its work and still say it failed. Better in beta 6.",
    android: "Starting a new Claude Code task from the phone is always refused. Fixed in beta 6.",
  },
  "2.0.0-beta.4": {
    windows: "Pairing a new phone needs commands in a terminal, and the QR code does not carry the PC's address. Fixed in beta 4.1.",
  },
  "2.0.0-beta.3": {
    windows: "Setup can show \"The term 'py' is not recognized\" on a PC without the py command. Fixed in beta 4.",
  },
  "2.0.0-beta.2": {
    windows:
      "Don't install this version on a new PC: Iris does not start, because the installer is missing files. Updating from beta 1 with it fails the same way. Use beta 6 instead.",
  },
};
