// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { JarvisClient } from "../api";
import Files from "./Files";

afterEach(cleanup);

function setup() {
  const fileShares = vi.fn().mockResolvedValue({
    shares: [
      { id: "one", path: "C:/One", name: "One", write: true, available: true, inbox: false },
      { id: "two", path: "C:/Two", name: "Two", write: true, available: true, inbox: false },
    ],
    history: [],
  });
  const listFiles = vi.fn(async (share: string, path: string) => ({
    items: path ? [] : [
      { name: share === "one" ? "Archive" : "Incoming", dir: true, size: 0, modified: 1, hidden: false, cloud: false },
      { name: "report.txt", dir: false, size: 12, modified: 1, hidden: false, cloud: false },
    ],
  }));
  const request = vi.fn().mockResolvedValue({ ok: true });
  const uploadFile = vi.fn().mockResolvedValue(undefined);
  const client = Object.assign(Object.create(JarvisClient.prototype), {
    fileShares, listFiles, request, uploadFile,
  }) as JarvisClient;
  render(<Files client={client} />);
  return { listFiles, request, uploadFile };
}

describe("Files", () => {
  it("lists a shared folder in each pane", async () => {
    setup();
    const left = within(await screen.findByRole("region", { name: "Left pane" }));
    const right = within(screen.getByRole("region", { name: "Right pane" }));
    await left.findByRole("option", { name: /Archive/ });
    await right.findByRole("option", { name: /Incoming/ });
    expect(screen.queryByRole("button", { name: /(?:copy|move) to other side/i })).toBeNull();
  });

  it("moves the keyboard cursor, opens a folder, and goes back up", async () => {
    const { listFiles } = setup();
    const list = await screen.findByRole("listbox", { name: "Left files" });
    const folder = await within(list).findByRole("option", { name: /Archive/ });
    const file = within(list).getByRole("option", { name: /report.txt/ });
    list.focus();
    fireEvent.keyDown(list, { key: "ArrowDown" });
    expect(list.getAttribute("aria-activedescendant")).toBe(file.id);
    fireEvent.keyDown(list, { key: "ArrowUp" });
    expect(list.getAttribute("aria-activedescendant")).toBe(folder.id);
    fireEvent.keyDown(list, { key: "Enter" });
    await waitFor(() => expect(listFiles).toHaveBeenCalledWith("one", "Archive"));
    await screen.findByText("Empty folder.");
    fireEvent.keyDown(list, { key: "Backspace" });
    await within(list).findByRole("option", { name: /Archive/ });
  });

  it("uploads a picked file to the open folder in the right pane", async () => {
    const { uploadFile } = setup();
    const right = within(await screen.findByRole("region", { name: "Right pane" }));
    const list = right.getByRole("listbox");
    await within(list).findByRole("option", { name: /Incoming/ });
    fireEvent.keyDown(list, { key: "Enter" });
    await right.findByText("Empty folder.");
    const file = new File(["contents"], "local.txt");
    fireEvent.change(right.getByLabelText("Upload files"), { target: { files: [file] } });
    await waitFor(() => expect(uploadFile).toHaveBeenCalledWith("two", "Incoming", file));
  });

  it("waits for confirmation before deleting selected entries", async () => {
    const { request } = setup();
    const left = within(await screen.findByRole("region", { name: "Left pane" }));
    fireEvent.click(await left.findByRole("option", { name: /report.txt/ }));
    fireEvent.click(left.getByRole("button", { name: "Delete selected" }));
    const first = within(await screen.findByRole("dialog", { name: "Delete selected items" }));
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(first.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(left.getByRole("button", { name: "Delete selected" }));
    const second = within(await screen.findByRole("dialog", { name: "Delete selected items" }));
    fireEvent.click(second.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith("/api/v1/connect/files/change", {
      method: "POST",
      body: JSON.stringify({ op: "delete", share: "one", path: "report.txt", confirmed: true }),
    }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});
