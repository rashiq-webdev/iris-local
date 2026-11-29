// @vitest-environment jsdom
import { createRoot } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { describe, expect, it, vi } from "vitest";
import { JarvisClient } from "../api";
import ModelChoice from "./ModelChoice";

describe("ModelChoice", () => {
  it("shows the selection and estimated memory, then selects and loads independently", async () => {
    const client = new JarvisClient();
    const name = "qwen3.5:4b";
    const initial = "qwen3.5:9b";
    let selected = initial;
    const request = vi.spyOn(client, "request").mockImplementation(async (_path, init) => {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        if (body.action === "load") return { loaded: body.model };
        selected = body.model;
        return { selected };
      }
      return { selected, options: [{ name, vram_mb: 4096 }, { name: initial, vram_mb: null }] };
    });
    const onLoad = vi.fn();
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    try {
      await act(async () => {
        root.render(<ModelChoice client={client} models={null} onLoad={onLoad} />);
      });
      expect(container.textContent).toContain(`Selected: ${initial}`);
      expect(container.textContent).toContain("4.0 GB GPU memory");
      expect(container.querySelector<HTMLButtonElement>(`[aria-label="Select ${initial}"]`)?.disabled).toBe(true);

      const choose = container.querySelector<HTMLButtonElement>(`[aria-label="Select ${name}"]`)!;
      await act(async () => { choose.click(); });
      expect(container.textContent).toContain(`Selected: ${name}`);
      expect(choose.disabled).toBe(true);
      expect(request).toHaveBeenCalledWith("/api/v1/models/choice", {
        method: "POST", body: JSON.stringify({ action: "select", model: name }),
      });
      expect(onLoad).not.toHaveBeenCalled();

      const load = container.querySelector<HTMLButtonElement>(`[aria-label="Load ${initial}"]`)!;
      await act(async () => { load.click(); });
      expect(request).toHaveBeenCalledWith("/api/v1/models/choice", {
        method: "POST", body: JSON.stringify({ action: "load", model: initial }),
      });
      expect(onLoad).toHaveBeenCalledOnce();
      expect(container.textContent).toContain(`Selected: ${name}`);
    } finally {
      act(() => root.unmount());
      container.remove();
      vi.unstubAllGlobals();
    }
  });
});
