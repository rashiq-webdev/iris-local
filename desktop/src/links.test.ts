// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { handleLinks } from "./links";

const invoke = vi.hoisted(() => vi.fn(async () => undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke }));

beforeEach(() => { document.body.innerHTML = ""; });
afterEach(() => { invoke.mockClear(); });

it("a link to a web page opens in the person's browser, and other links are left alone", async () => {
  handleLinks();
  document.body.innerHTML = '<a target="_blank" href="http://www.apache.org/licenses/"><b id="web">Licence</b></a><a id="own" href="#x">Here</a>';
  const click = new MouseEvent("click", { bubbles: true, cancelable: true });
  document.getElementById("web")!.dispatchEvent(click);
  await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith("open_link", { link: "https://www.apache.org/licenses/" }));
  expect(click.defaultPrevented).toBe(true);
  document.getElementById("own")!.click();
  await Promise.resolve();
  expect(invoke).toHaveBeenCalledTimes(1);
});
