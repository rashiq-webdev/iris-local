// Serious problems found in a published build after its release, by version and platform. Shown next to its download.
export const KNOWN_PROBLEMS: Record<string, { windows?: string; android?: string; linux?: string }> = {
  "2.0.0-beta.2": {
    windows:
      "Don't install this version on a new PC: Iris does not start, because the installer is missing files. Updating from beta 1 with it fails the same way. Beta 3 with the fix is being prepared.",
  },
};
