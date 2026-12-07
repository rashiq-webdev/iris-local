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
  const hint = button.parentElement!.nextElementSibling as HTMLSpanElement;
  expect(hint.textContent).toBe("Start the deep brain in AI Hub > Brains to use Deep");
  expect(hint.hidden).toBe(false);
  expect(button.getAttribute("aria-describedby")?.split(" ")).toContain(hint.id);
  expect(host.querySelectorAll("button")).toHaveLength(1);
  button.click();
  expect(onChange).not.toHaveBeenCalled();
});

it("turns Deep off by itself when it was left on but the deep brain is not running, and can always be turned off", async () => {
  const onChange = vi.fn();
  await act(async () => {
    root.render(<DeepBrainToggle selected onChange={onChange} getStatus={vi.fn().mockResolvedValue({ running: false })} />);
  });
  expect(onChange).toHaveBeenCalledWith(false);  // chat stops sending brain: "deep" (which always failed)
  expect(host.textContent).toContain("Deep was turned off");
  // even when the status cannot be read, a selected Deep can be switched off by the user
  const failing = vi.fn();
  await act(async () => {
    root.render(<DeepBrainToggle selected onChange={failing} getStatus={vi.fn().mockRejectedValue(new Error("x"))} />);
  });
  const button = host.querySelector("button")!;
  expect(button.disabled).toBe(false);
  act(() => button.click());
  expect(failing).toHaveBeenCalledWith(false);
});

it("opens Models when navigation is available and Deep is disabled", async () => {
  const getStatus = vi.fn().mockResolvedValue({ running: false });
  const onOpenModels = vi.fn();
  await act(async () => {
    root.render(
      <DeepBrainToggle selected={false} onChange={vi.fn()} getStatus={getStatus} onOpenModels={onOpenModels} />,
    );
  });
  const models = host.querySelectorAll("button")[1];
  expect(models.textContent).toBe("Open Models");
  act(() => models.click());
  expect(onOpenModels).toHaveBeenCalledOnce();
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
  expect(host.textContent).not.toContain("Start the deep brain in AI Hub > Brains");
  act(() => button.click());
  expect(onChange).toHaveBeenCalledWith(true);
});
