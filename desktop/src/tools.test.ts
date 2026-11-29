// @vitest-environment node
import { describe, expect, it } from "vitest";
import { describeTool } from "./tools";

describe("describeTool", () => {
  it.each([
    ["web_search", "Searched the web"],
    ["read_webpage", "Read a web page"],
    ["open_app", "Opened an app"],
    ["system_overview", "Checked the PC"],
    ["top_processes", "Listed busy programs"],
    ["play_on_youtube", "Played on YouTube"],
  ])("uses the friendly label for %s", (name, label) => {
    expect(describeTool(`${name} ok`)).toEqual({ name, label, outcome: "ok" });
  });

  it.each(["denied", "failed", "denied/failed", "notok", "denied ok", ""])(
    "reports android_call with result %j as failed",
    (result) => {
      expect(describeTool(`android_call ${result}`)).toEqual({
        name: "android_call", label: "Android call", outcome: "failed",
      });
    },
  );
});
