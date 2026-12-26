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
  it("turns a folder's Writable switch off and on, and the switch follows what the server saved", async () => {
    const shares = [
      { id: "one", path: "C:/One", name: "One", write: true, available: true, inbox: false },
      { id: "two", path: "C:/Two", name: "Two", write: false, available: true, inbox: false },
    ];
    const fileShares = vi.fn().mockResolvedValue({ shares: structuredClone(shares), history: [] });
    const request = vi.fn(async (_path: string, init?: RequestInit) => {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        const target = shares.find((s) => s.id === body.id)!;
        if (typeof body.write === "boolean") target.write = body.write;
        return { ok: true, shares: structuredClone(shares) };
      }
      return { ok: true };
    });
    const listFiles = vi.fn().mockResolvedValue({ items: [] });
    const client = Object.assign(Object.create(JarvisClient.prototype), { fileShares, listFiles, request }) as JarvisClient;
    render(<Files client={client} />);
    const one = (await screen.findAllByRole("checkbox", { name: /Writable/ }))[0] as HTMLInputElement;
    const two = (await screen.findAllByRole("checkbox", { name: /Writable/ }))[1] as HTMLInputElement;
    expect([one.checked, two.checked]).toEqual([true, false]);
    fireEvent.click(one);                       // turn One off: no question, then the switch shows off
    await waitFor(() => expect((screen.getAllByRole("checkbox", { name: /Writable/ })[0] as HTMLInputElement).checked).toBe(false));
    fireEvent.click(two);                       // turn Two on: asks first, then saves ON (it used to save OFF)
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "OK" }));
    await waitFor(() => expect((screen.getAllByRole("checkbox", { name: /Writable/ })[1] as HTMLInputElement).checked).toBe(true));
    expect(request).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
      body: JSON.stringify({ op: "update", id: "two", write: true }) }));
  });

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

describe("Files: the first share", () => {
  function open(shares: unknown[] = []) {
    const request = vi.fn(async () => ({ ok: true, shares: [{ id: "d", path: "C:/Users/me/Downloads", name: "Downloads", write: false, available: true, inbox: false }] }));
    const client = Object.assign(Object.create(JarvisClient.prototype), {
      fileShares: vi.fn().mockResolvedValue({ shares, history: [] }), listFiles: vi.fn().mockResolvedValue({ items: [] }), request,
    }) as JarvisClient;
    render(<Files client={client} />);
    return request;
  }

  it("shows no empty file browser before anything is shared, and says what to do next after a share", async () => {
    open();
    await screen.findByText(/Nothing is shared yet/);
    expect(screen.queryByRole("region", { name: "Left pane" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Transfers" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Share Downloads" }));
    const said = await screen.findByText(/Downloads is shared/);
    expect(said.getAttribute("role")).toBe("status");
    expect(said.textContent).toContain("Downloads is shared (read-only)");
    expect(said.textContent).toContain("in My devices, turn on");
    expect(await screen.findByRole("region", { name: "Left pane" })).toBeTruthy();
  });

  it("takes a path pasted with Windows' quotes around it", async () => {
    const request = open();
    fireEvent.change(await screen.findByLabelText("Another folder"), { target: { value: '"D:\\Photos"' } });
    fireEvent.click(screen.getByRole("button", { name: "Share" }));
    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(JSON.parse(String((request.mock.calls[0] as unknown as [string, RequestInit])[1].body)).path).toBe("D:\\Photos");
  });
});
