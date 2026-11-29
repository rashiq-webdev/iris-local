// @vitest-environment jsdom
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { DeepBrainToggle } from "./DeepBrainToggle";

let host: HTMLDivElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

it("disables Deep and explains how to start it when Colibri is stopped", async () => {
  const getStatus = vi.fn().mockResolvedValue({ running: false });
  const onChange = vi.fn();
  await act(async () => {
    root.render(<DeepBrainToggle selected={false} onChange={onChange} getStatus={getStatus} />);
  });
  const button = host.querySelector("button")!;
  expect(button.disabled).toBe(true);
  expect(button.parentElement?.title).toContain("Start it in Models.");
  button.click();
  expect(onChange).not.toHaveBeenCalled();
});

it("lets the user select Deep when Colibri is running", async () => {
  const getStatus = vi.fn().mockResolvedValue({ running: true });
  const onChange = vi.fn();
  await act(async () => {
    root.render(<DeepBrainToggle selected={false} onChange={onChange} getStatus={getStatus} />);
  });
  const button = host.querySelector("button")!;
  expect(button.disabled).toBe(false);
  expect(button.getAttribute("aria-pressed")).toBe("false");
  expect(button.parentElement?.title).toContain("slower");
  act(() => button.click());
  expect(onChange).toHaveBeenCalledWith(true);
});
