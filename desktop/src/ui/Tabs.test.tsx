// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import Tabs, { useRememberedTab } from "./Tabs";

const tabs = [
  { id: "devices", label: "Devices" },
  { id: "pair", label: "Pair" },
  { id: "privacy", label: "Privacy & network" },
];
const storageKey = "jarvis.tab.tabs-test";

function Example() {
  const [remembered, select] = useRememberedTab("tabs-test", tabs);
  const active = remembered ?? "devices";
  return <Tabs tabs={tabs} active={active} onChange={select} label="Device sections">{active} content</Tabs>;
}

afterEach(() => {
  cleanup();
  try {
    window.localStorage.removeItem(storageKey);
  } catch {
    // Storage can be unavailable.
  }
});

it("moves focus and selection with the arrow, Home and End keys", () => {
  render(<Example />);
  const devices = screen.getByRole("tab", { name: "Devices" });
  const pair = screen.getByRole("tab", { name: "Pair" });
  const privacy = screen.getByRole("tab", { name: "Privacy & network" });
  devices.focus();
  fireEvent.keyDown(devices, { key: "ArrowRight" });
  expect(document.activeElement).toBe(pair);
  expect(pair.getAttribute("aria-selected")).toBe("true");
  expect(pair.tabIndex).toBe(0);
  expect(devices.tabIndex).toBe(-1);
  fireEvent.keyDown(pair, { key: "Home" });
  fireEvent.keyDown(devices, { key: "ArrowLeft" });
  expect(document.activeElement).toBe(privacy);
  fireEvent.keyDown(privacy, { key: "Home" });
  expect(document.activeElement).toBe(devices);
  fireEvent.keyDown(devices, { key: "End" });
  expect(screen.getByRole("tab", { selected: true })).toBe(privacy);
});

it("restores the chosen tab and labels its panel with that tab", () => {
  const { unmount } = render(<Example />);
  fireEvent.click(screen.getByRole("tab", { name: "Pair" }));
  unmount();
  render(<Example />);
  const pair = screen.getByRole("tab", { name: "Pair", selected: true });
  const panel = screen.getByRole("tabpanel", { name: "Pair" });
  expect(panel.getAttribute("aria-labelledby")).toBe(pair.id);
  expect(pair.getAttribute("aria-controls")).toBe(panel.id);
});
