import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import Visualizer, { useStaticIndicator, visualizerState } from "./Visualizer";

describe("Live call visualizer", () => {
  it("maps call and approval phases to their visual states", () => {
    expect(visualizerState(false, "Speaking…")).toBe("idle");
    expect(visualizerState(true, "Listening…")).toBe("listening");
    expect(visualizerState(true, "Say yes or no…")).toBe("listening");
    expect(visualizerState(true, "Thinking…")).toBe("thinking");
    expect(visualizerState(true, "Checking your answer…")).toBe("thinking");
    expect(visualizerState(true, "Waiting for your approval…")).toBe("thinking");
    expect(visualizerState(true, "Asking you…")).toBe("speaking");
    expect(visualizerState(true, "Speaking…")).toBe("speaking");
  });

  it("uses a static indicator for either reduced-motion preference and outside a call", () => {
    expect(useStaticIndicator(true, true, false)).toBe(true);
    expect(useStaticIndicator(true, false, true)).toBe(true);
    expect(useStaticIndicator(true, true, true)).toBe(true);
    expect(useStaticIndicator(false, false, false)).toBe(true);
    expect(useStaticIndicator(true, false, false)).toBe(false);
  });

  it("renders the static state without a canvas or a level read during server rendering", () => {
    const html = renderToStaticMarkup(
      <Visualizer inCall status="Thinking…" readLevel={() => {
        throw new Error("Static indicators do not sample audio");
      }} />,
    );
    expect(html).toContain('role="status"');
    expect(html).toContain("Thinking…");
    expect(html).toContain("dashed");
    expect(html).not.toContain("<canvas");
  });
});
