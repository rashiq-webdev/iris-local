// Branding guards for the desktop app (IRIS program P1a). The cross-platform ratchet lives in
// tests/test_branding_guard.py; this file holds the desktop-only checks.
import { expect, it } from "vitest";
import { BRAND, COMPAT } from "./branding";
import appSource from "./App.tsx?raw";
import navSource from "./nav.tsx?raw";
import onboardingSource from "./onboardingApi.ts?raw";
import themeSource from "./theme.ts?raw";
import indexHtml from "../index.html?raw";
import tauriConfig from "../src-tauri/tauri.conf.json?raw";
import brandingRs from "../src-tauri/src/branding.rs?raw";
import installerHooks from "../src-tauri/installer-hooks.nsh?raw";

const config = JSON.parse(tauriConfig);

it("keeps the two names distinct and the wake phrase unchanged", () => {
  expect(BRAND.assistant).toBe("Iris");
  expect(BRAND.product).toBe("IRIS Local");
  expect(BRAND.assistant).not.toBe(BRAND.product);
  expect(BRAND.wakePhrase).toBe("Hey Jarvis"); // no "Hey Iris" model exists
  expect(BRAND.setup).toBe("Iris Setup");
  expect(BRAND.help).toBe("Iris Help");
});

it("leaves the internal identifiers alone", () => {
  expect(config.productName).toBe(COMPAT.tauriProductName);
  expect(config.productName).toBe("Iris"); // the installer identity (the 2026-12 rename; the installer removes the old "Jarvis" install)
  expect(config.mainBinaryName).toBe("iris-desktop");
  expect(config.bundle.publisher).toBe("Iris");
  expect(config.identifier).toBe(COMPAT.tauriIdentifier);
  expect(config.identifier).toBe("local.jarvis.desktop"); // the WebView data folder holds the onboarding flags
  expect(COMPAT.storagePrefix).toBe("jarvis.");
  const storage = themeSource + appSource + navSource + onboardingSource;
  for (const key of ["jarvis.reducedMotion", "jarvis.favourites", "jarvis.onboarding"]) expect(storage).toContain(key);
});

it("takes the window titles and the HTML title from the assistant name", () => {
  expect(config.app.windows.map((w: { title: string }) => w.title)).toEqual([BRAND.assistant, BRAND.assistant]);
  expect(indexHtml).toContain(`<title>${BRAND.assistant}</title>`);
  const rust = brandingRs;
  expect(rust).toContain(`ASSISTANT_NAME: &str = "${BRAND.assistant}"`);
  expect(rust).toContain(`PRODUCT_NAME: &str = "${BRAND.product}"`);
  expect(rust).toContain(`DESKTOP_APP_NAME: &str = "${BRAND.desktopApp}"`);
  const prompt = `Set up ${BRAND.live} (optional)?$\\r$\\n$\\r$\\n${BRAND.live} is hands-free voice calls with ${BRAND.assistant}.`;
  expect(installerHooks).toContain(prompt);
  expect(installerHooks).toContain(`after you choose Yes, ${BRAND.assistant} opens a setup screen`);
});

const modules = import.meta.glob<string>(["./**/*.ts", "./**/*.tsx", "!./**/*.test.ts", "!./**/*.test.tsx"], {
  query: "?raw", import: "default", eager: true,
});

// A standalone display word, not an identifier (JarvisClient, Jarvis-Server, Jarvis.kt) and not the wake phrase.
const LEGACY = /(?<![\w\-./$@])Jarvis(?![\w\-]|\.\w|::)/;
// Spoken text and the voice-lock enrolment phrase are P2a (prompts and spoken text): listed, not forgotten.
const ALLOWED = [
  { file: "views/Chat.tsx", line: "void say(`Jarvis needs your approval" },
  { file: "views/VoiceLock.tsx", line: '"Jarvis, what is my GPU temperature right now?"' },
  { file: "views/aiHubFixture.ts", line: "" }, // fixture data standing in for server text
];

it("hard-codes no display name outside the branding constants", () => {
  const found: string[] = [];
  for (const [path, source] of Object.entries(modules)) {
    const name = path.replace(/^\.\//, "");
    if (name === "branding.ts") continue;
    let inBlock = false;
    for (const line of source.split(/\r?\n/)) {
      const text = line.trim();
      if (inBlock) { inBlock = !text.includes("*/"); continue; }
      if (text.startsWith("/*") && !text.includes("*/")) { inBlock = true; continue; }
      if (text.startsWith("//") || text.startsWith("*") || text.startsWith("/*")) continue;
      const masked = line.replace(/Hey,? Jarvis/gi, "");
      if (!LEGACY.test(masked)) continue;
      if (ALLOWED.some((a) => a.file === name && line.includes(a.line))) continue;
      found.push(`${name}: ${text.slice(0, 100)}`);
    }
  }
  expect(found).toEqual([]);
});
