// @vitest-environment jsdom
import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { confirmAsk, promptAsk } from "./ask";

async function settle() {
  await act(async () => undefined);
}

describe("asking the user", () => {
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("confirms only with the action button, and says what it is", async () => {
    const answer = confirmAsk("Remove the phone?\nIt must pair again.", { title: "Remove this device", action: "Remove", danger: true });
    await settle();
    expect(screen.getByRole("heading", { name: "Remove this device" })).toBeTruthy();
    expect(screen.getByText("It must pair again.")).toBeTruthy();
    const remove = screen.getByRole("button", { name: "Remove" });
    expect(remove.className).toContain("danger");
    fireEvent.click(remove);
    expect(await answer).toBe(true);
  });

  it("cancel and Esc mean no", async () => {
    const cancelled = confirmAsk("Stop sharing?");
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await cancelled).toBe(false);
    const escaped = confirmAsk("Stop sharing?");
    await settle();
    fireEvent(document.querySelector("dialog")!, new Event("cancel", { cancelable: true }));
    expect(await escaped).toBe(false);
  });

  it("a prompt returns the trimmed text, never an empty answer", async () => {
    const reply = promptAsk("Reply to Mum", { action: "Send" });
    await settle();
    const send = screen.getByRole("button", { name: "Send" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  on my way  " } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await reply).toBe("on my way");
  });
});
