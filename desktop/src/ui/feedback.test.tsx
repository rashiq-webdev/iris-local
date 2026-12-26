// @vitest-environment jsdom
// @ts-nocheck  (one test here reads the style files with Node; the app's tsconfig has no Node types)
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import Loading from "./Loading";
import RefreshButton from "./RefreshButton";
import Tabs from "./Tabs";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

const button = () => screen.getByRole("button", { name: "Refresh" });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it("shows a refresh working, then that it is updated, then rests", async () => {
  const refresh = vi.fn(async () => true);
  render(<RefreshButton onRefresh={refresh} />);
  fireEvent.click(button());
  expect(button().dataset.state).toBe("busy");
  fireEvent.click(button());                       // a second press while it works starts nothing
  expect(refresh).toHaveBeenCalledTimes(1);
  await wait(400);
  expect(button().dataset.state).toBe("done");
  expect(screen.getByRole("status").textContent).toBe("Updated");
  await wait(1600);
  expect(button().dataset.state).toBe("idle");
  expect(screen.getByRole("status").textContent).toBe("");
});

it.each([["answers false", async () => false], ["throws", async () => { throw new Error("offline"); }]])(
  "never says updated when the refresh %s", async (_name, refresh) => {
    render(<RefreshButton onRefresh={refresh} />);
    fireEvent.click(button());
    await wait(400);
    expect(button().dataset.state).toBe("idle");
    expect(screen.getByRole("status").textContent).toBe("");
  });

it("says what is loading, once, to a screen reader", () => {
  render(<Loading announce label="Loading models…" />);
  expect(screen.getByRole("status").textContent).toBe("Loading models…");
});

it("slides the highlight only when it could measure the tabs, and never adds a tab", () => {
  const tabs = [{ id: "a", label: "A" }, { id: "b", label: "B" }];
  const show = (active: string) => <Tabs tabs={tabs} active={active} onChange={() => undefined} label="T">x</Tabs>;
  const { rerender } = render(show("a"));
  const list = screen.getByRole("tablist");
  expect(list.hasAttribute("data-marked")).toBe(false);   // nothing measured: the ordinary highlight stays
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(80);
  vi.spyOn(HTMLElement.prototype, "offsetLeft", "get").mockImplementation(function (this: HTMLElement) {
    return this.textContent === "B" ? 88 : 0;
  });
  rerender(show("b"));
  const mark = list.querySelector<HTMLElement>(".slide-mark")!;
  expect(list.hasAttribute("data-marked")).toBe(true);
  expect(mark.style.transform).toMatch(/^translate\(88px/);
  expect(mark.style.transition).toBe("none");             // the first place is not a journey
  rerender(show("a"));
  expect(mark.style.transform).toMatch(/^translate\(0px/);
  expect(mark.style.transition).toBe("");
  expect(screen.getAllByRole("tab")).toHaveLength(2);
});

it("stands still for people who asked for less motion", () => {
  const css = (name: string) => readFileSync(resolve(process.cwd(), "src", name), "utf8");
  const still = /--motion: 0ms; --move: 0ms;/g;
  expect(css("styles.css").match(still)).toHaveLength(2);   // the Windows setting and Iris's own switch
  // Everything that is timed uses those two, except the endless loops, which are switched off by name.
  const motion = css("motion.css");
  const loops = [...motion.matchAll(/^(.*) \{[^}]*animation: \w+ [^}]*infinite/gm)].map((found) => found[1]);
  expect(loops).toEqual(['.refresh[data-state="busy"] > .icon', ".loading-line"]);
  for (const loop of loops) expect(motion.split("@media (prefers-reduced-motion: reduce)")[1].split(loop)).toHaveLength(3);
});
