// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { HelpClient, HelpTour } from "../helpApi";
import { findAnchor, isTourAnchor, TOUR_ANCHORS } from "../tourAnchors";
import { pausedTour, startTour, TourHost } from "./Tour";

const TOUR: HelpTour = {
  id: "first-conversation", title: "T", summary: "S", article_id: null, language_shown: "en", tamil_fallback: false, tamil_reviewed: false,
  steps: [
    { anchor: "chat-input", screen: "chat", tab: null, title: "Type", body: "Write here." },
    { anchor: "devices-pair", screen: "devices", tab: "pair", title: "Pair", body: "Press the button." },
    { anchor: "x\"] , body , [data-x=\"", screen: "chat", tab: null, title: "Odd", body: "Not a real anchor." },
    { anchor: null, screen: "chat", tab: null, title: "Done step", body: "No highlight." },
  ],
};

function mount(tour: HelpTour = TOUR) {
  const request = vi.fn(async () => tour);
  const onNavigate = vi.fn();
  render(<><button>opener</button><textarea data-tour="chat-input" /><button data-tour="devices-pair">Pair</button>
    <TourHost client={{ request } as unknown as HelpClient} onNavigate={onNavigate} /></>);
  return { request, onNavigate };
}
const begin = async (resume = false) => { await act(async () => { startTour("first-conversation", resume); }); };

beforeEach(() => {
  window.localStorage.clear();
  // jsdom has no layout: pretend every element is visible
  Object.defineProperty(HTMLElement.prototype, "offsetParent", { configurable: true, get() { return document.body; } });
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

it("only resolves anchors from the fixed registry", () => {
  render(<><button data-tour="chat-send">x</button><button data-tour="not-registered">y</button></>);
  Object.defineProperty(HTMLElement.prototype, "offsetParent", { configurable: true, get() { return document.body; } });
  expect(isTourAnchor("chat-send")).toBe(true);
  expect(TOUR_ANCHORS).toContain("chat-send");
  expect(findAnchor("chat-send")).not.toBeNull();
  expect(findAnchor("not-registered")).toBeNull();
  expect(findAnchor('x"] , body , [data-x="')).toBeNull();
  expect(findAnchor(null)).toBeNull();
});

it("shows a step as a labelled non-modal dialog, highlights the real element and shows the screen", async () => {
  const { onNavigate } = mount();
  await begin();
  const dialog = await screen.findByRole("dialog", { name: "Type" });
  expect(dialog.getAttribute("aria-modal")).toBe("false");
  expect(screen.getByText("Step 1 of 4")).toBeTruthy();
  expect(screen.getByText("Write here.")).toBeTruthy();
  expect(onNavigate).toHaveBeenCalledWith("chat", undefined);
  await waitFor(() => expect(screen.getByTestId("tour-ring")).toBeTruthy());
  expect(document.activeElement).toBe(dialog);
});

it("goes next and back, asks for the step's tab, and shows no highlight for an unregistered anchor", async () => {
  const { onNavigate } = mount();
  await begin();
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  expect(screen.getByText("Press the button.")).toBeTruthy();
  expect(onNavigate).toHaveBeenLastCalledWith("devices", "pair");
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(screen.getByText("Write here.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Not a real anchor.")).toBeTruthy();
  await waitFor(() => expect(screen.queryByTestId("tour-ring")).toBeNull());
});

it("Escape pauses and Resume continues at the same step; Skip forgets it", async () => {
  mount();
  await begin();
  fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(pausedTour()).toEqual({ id: "first-conversation", step: 1 });
  await begin(true);
  expect(await screen.findByText("Step 2 of 4")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Skip tour" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(pausedTour()).toBeNull();
});

it("finishes on the last step and clears the saved progress", async () => {
  mount();
  await begin();
  for (let i = 0; i < 3; i += 1) fireEvent.click(await screen.findByRole("button", { name: "Next" }));
  expect(screen.getByText("No highlight.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(pausedTour()).toBeNull();
});

it("shows the not-reviewed notice for Tamil tour text", async () => {
  mount({ ...TOUR, notice: "tamil_not_reviewed" });
  await begin();
  expect(await screen.findByRole("note")).toBeTruthy();
});
