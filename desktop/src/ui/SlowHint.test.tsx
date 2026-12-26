// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import SlowHint from "./SlowHint";

afterEach(() => { cleanup(); vi.useRealTimers(); });

it("says nothing for a quick answer, then why it is slow and for how long", async () => {
  vi.useFakeTimers();
  render(<SlowHint />);
  await act(async () => { await vi.advanceTimersByTimeAsync(5_000); });
  expect(screen.queryByText(/still working/)).toBeNull();
  await act(async () => { await vi.advanceTimersByTimeAsync(80_000); });
  expect(screen.getByText(/still working \(1 min 25 s\).*first answer takes the longest/)).toBeTruthy();
});
