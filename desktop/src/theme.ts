/**
 * Appearance choices on this PC (docs/product/DESIGN_SYSTEM.md): the theme and reduced motion. Stored in localStorage
 * as a convenience only; without it the app follows Windows (system theme, system motion setting).
 */
export type Theme = "system" | "light" | "dark" | "amoled";
export const THEMES: { id: Theme; label: string }[] = [
  { id: "system", label: "Same as Windows" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
  { id: "amoled", label: "AMOLED black" },
];

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // private or blocked storage: the choice lasts until the window closes
  }
}

export function savedTheme(): Theme {
  const value = read("jarvis.theme");
  // Dark by default: the Stitch redesign (2026-12-01). "Same as Windows" is still a choice.
  return THEMES.some((theme) => theme.id === value) ? (value as Theme) : "dark";
}

export function savedReducedMotion(): boolean {
  return read("jarvis.reducedMotion") === "1";
}

export function applyAppearance(theme: Theme = savedTheme(), reducedMotion = savedReducedMotion()) {
  const root = document.documentElement;
  root.dataset.theme = theme;
  if (reducedMotion) root.dataset.motion = "reduced";
  else delete root.dataset.motion;
}

export function setTheme(theme: Theme) {
  write("jarvis.theme", theme);
  applyAppearance(theme);
}

export function setReducedMotion(on: boolean) {
  write("jarvis.reducedMotion", on ? "1" : "0");
  applyAppearance(savedTheme(), on);
}
