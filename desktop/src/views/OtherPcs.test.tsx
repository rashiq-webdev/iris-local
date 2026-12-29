// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { IrisClient } from "../api";
import OtherPcs, { keyInput } from "./OtherPcs";

const pc = { id: "a1b2c3d4e5f6", name: "Study PC", added: "", addresses: ["192.168.1.20:8766"] };
const everything = ["assistant", "screen.view", "screen.input", "files.read", "files.write", "clipboard"];

function make(over: Record<string, unknown> = {}) {
  return {
    otherPcs: vi.fn().mockResolvedValue({ pcs: [pc], max: 10 }),
    otherPcInfo: vi.fn().mockResolvedValue({ ...pc, online: true, way: "home", ms: 12, grants: everything }),
    lookAtPc: vi.fn().mockResolvedValue({ address: "192.168.1.20:8766", compare: true, fingerprint: "F".repeat(64), check_code: "AAAA-BBBB-CCCC-DDDD-EEEE" }),
    pairWithPc: vi.fn().mockResolvedValue({ ok: true, pc }),
    findPcs: vi.fn().mockResolvedValue({ found: [{ address: "192.168.1.20:8766", saved: false }] }),
    otherPcClipboard: vi.fn().mockResolvedValue({ ok: true, length: 5 }),
    otherPcFiles: vi.fn().mockImplementation(async (_id: string, share?: string) => (share
      ? { items: [{ name: "Trip", dir: true, size: 0 }, { name: "a.txt", dir: false, size: 2048 }, { name: "secret", dir: false, size: 1, hidden: true }] }
      : { shares: [{ id: "s1", name: "Papers", write: true }] })),
    copyFromOtherPc: vi.fn().mockResolvedValue({ ok: true, name: "a (2).txt", size: 2048 }),
    sendToOtherPc: vi.fn().mockResolvedValue({ ok: true, name: "b.txt" }),
    removeOtherPc: vi.fn().mockResolvedValue({ ok: true, told: false }),
    watchOtherPc: vi.fn().mockReturnValue({ send: vi.fn(), close: vi.fn() }),
    ...over,
  };
}
const show = (client: ReturnType<typeof make>) => render(<OtherPcs client={client as unknown as IrisClient} />);
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

afterEach(cleanup);

describe("Other PCs", () => {
  it("connects only after the check code was shown, with the certificate that was compared", async () => {
    const client = make({ otherPcs: vi.fn().mockResolvedValue({ pcs: [], max: 10 }) });
    show(client);
    fireEvent.change(await screen.findByLabelText("Address of the other PC"), { target: { value: " 192.168.1.20 " } });
    press("Next");
    expect((await screen.findByLabelText("Check code")).textContent).toBe("AAAA-BBBB-CCCC-DDDD-EEEE");
    expect(client.pairWithPc).not.toHaveBeenCalled();
    const connect = screen.getByRole("button", { name: "The codes match, connect" }) as HTMLButtonElement;
    expect(connect.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("6-digit code from the other PC"), { target: { value: "123 456" } });
    fireEvent.click(connect);
    await screen.findByText(/Connected to Study PC/);
    expect(client.pairWithPc).toHaveBeenCalledWith({ address: "192.168.1.20:8766", code: "123 456", name: "", fingerprint: "F".repeat(64) });
  });

  it("shows why a connection failed and lets the owner go back", async () => {
    const client = make({ otherPcs: vi.fn().mockResolvedValue({ pcs: [], max: 10 }), pairWithPc: vi.fn().mockRejectedValue(new Error("That code isn't right.")) });
    show(client);
    await screen.findByLabelText("Address of the other PC");
    press("Find on my network");
    fireEvent.click(await screen.findByRole("button", { name: "192.168.1.20:8766" }));
    fireEvent.change(await screen.findByLabelText("6-digit code from the other PC"), { target: { value: "123456" } });
    press("The codes match, connect");
    expect((await screen.findByRole("alert")).textContent).toBe("That code isn't right.");
    press("Back");
    screen.getByLabelText("Address of the other PC");
  });

  it("offers only what the other PC allows and names where to switch it on", async () => {
    show(make({ otherPcInfo: vi.fn().mockResolvedValue({ ...pc, online: true, way: "tailscale", ms: 40, grants: ["assistant"] }) }));
    await screen.findByText(/online · Tailscale · 40 ms/);
    for (const name of ["See its screen", "Files", "Get its copied text", "Send my copied text"]) {
      expect((screen.getByRole("button", { name }) as HTMLButtonElement).disabled).toBe(true);
    }
    screen.getByText(/On Study PC, open My devices, choose this PC/);
  });

  it("says when the PC doesn't answer and tries again on request", async () => {
    const otherPcInfo = vi.fn().mockRejectedValue(new Error("The other PC doesn't answer."));
    show(make({ otherPcInfo }));
    await screen.findByText("The other PC doesn't answer.");
    press("Try again");
    await waitFor(() => expect(otherPcInfo).toHaveBeenCalledTimes(2));
  });

  it("copies a file here and sends one there", async () => {
    const client = make();
    show(client);
    await screen.findByText(/online · home network/);
    press("Files");
    fireEvent.click(await screen.findByRole("button", { name: "Open" }));
    fireEvent.click(await screen.findByRole("button", { name: "Copy a.txt to this PC" }));
    await screen.findByText("a (2).txt is in this PC's Downloads folder.");
    expect(client.copyFromOtherPc).toHaveBeenCalledWith(pc.id, "s1", "a.txt");
    expect(screen.queryByText("secret")).toBeNull();
    const file = new File(["x"], "b.txt");
    fireEvent.change(screen.getByLabelText("Send a file here"), { target: { files: [file] } });
    await screen.findByText("b.txt is on Study PC.");
    expect(client.sendToOtherPc).toHaveBeenCalledWith(pc.id, "s1", "", file);
  });

  it("opens the live screen, sends the mouse and keys, and explains a stop", async () => {
    const send = vi.fn();
    let handlers: { onClose: (why: string) => void; onRefused: (why: string) => void } | undefined;
    const client = make({ watchOtherPc: vi.fn().mockImplementation((_id, given) => { handlers = given; return { send, close: vi.fn() }; }) });
    show(client);
    await screen.findByText(/online/);
    press("See and control");
    const picture = screen.getByLabelText("Live screen of Study PC");
    picture.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100 }) as DOMRect;
    fireEvent.keyDown(picture, { key: "a" });
    fireEvent.keyDown(picture, { key: "c", ctrlKey: true });
    fireEvent.wheel(picture, { deltaY: 200, clientX: 100, clientY: 50 });
    expect(send.mock.calls.map(([sent]) => sent)).toEqual([
      { type: "input", action: "type", text: "a" }, { type: "input", action: "key", key: "ctrl_c" },
      { type: "input", action: "scroll", amount: -2, x: 0.5, y: 0.5 }]);
    act(() => handlers?.onClose("The other PC says: The PC got locked."));
    expect(screen.getByRole("alert").textContent).toContain("got locked");
    press("Try again");
    expect(client.watchOtherPc).toHaveBeenCalledTimes(2);
  });

  it("removing says when the other PC still lists this one", async () => {
    const client = make();
    show(client);
    await screen.findByText(/online/);
    press("Remove");
    const buttons = await screen.findAllByRole("button", { name: "Remove", hidden: true });
    fireEvent.click(buttons[buttons.length - 1]);
    await screen.findByText(/remove this one in My devices too/);
  });

  it("keeps Files open when one check gets no answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const client = make();
      show(client);
      await waitFor(() => expect((screen.getByRole("button", { name: "Files" }) as HTMLButtonElement).disabled).toBe(false));
      press("Files");
      await screen.findByText("Papers");
      client.otherPcInfo.mockRejectedValueOnce(new Error("The other PC doesn't answer."));
      await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
      screen.getByText("The other PC doesn't answer.");
      screen.getByText("Papers");
      expect((screen.getByRole("button", { name: "See and control" }) as HTMLButtonElement).disabled).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("keys for the other PC", () => {
  const key = (name: string, over = {}) => keyInput({ key: name, ctrlKey: false, altKey: false, metaKey: false, shiftKey: false, ...over });
  it("types text, sends known keys and keeps the way out", () => {
    expect(key("அ")).toEqual({ action: "type", text: "அ" });
    expect(key("Enter")).toEqual({ action: "key", key: "enter" });
    expect(key("@", { ctrlKey: true, altKey: true, altGraph: true })).toEqual({ action: "type", text: "@" });
    expect(key("Tab", { shiftKey: true })).toBeNull();
    for (const name of ["Enter", "Delete", "ArrowLeft", "Home"]) expect(key(name, { shiftKey: true })).toBeNull();
    expect(key("Z", { shiftKey: true, ctrlKey: true })).toBeNull();
    expect(key("z", { ctrlKey: true })).toEqual({ action: "key", key: "ctrl_z" });
    expect(key("A", { shiftKey: true })).toEqual({ action: "type", text: "A" });
    expect(key("Backspace", { shiftKey: true })).toEqual({ action: "key", key: "backspace" });
    expect(key("F5")).toBeNull();
    expect(key("Shift", { shiftKey: true })).toBeNull();
    expect(key("x", { altKey: true })).toBeNull();
  });
});

describe("the live screen's messages", () => {
  it("draws first, then acknowledges; a piece that can't be drawn asks for the whole picture", async () => {
    const sent: string[] = [];
    const socket = { readyState: 1, send: (text: string) => { sent.push(text); }, close: () => undefined } as unknown as WebSocket;
    const client = new IrisClient("http://127.0.0.1:8765", async () => "t", vi.fn(), () => socket);
    const order: string[] = [];
    const onPicture = vi.fn().mockImplementationOnce(async () => { order.push(`drawn, ${sent.length} sent`); }).mockRejectedValueOnce(new Error("bad jpeg"));
    const onClose = vi.fn();
    client.watchOtherPc("x", { onPicture, onRefused: vi.fn(), onClose });
    const head = new TextEncoder().encode(JSON.stringify({ w: 4, h: 4, full: true, tiles: [] }));
    const data = new Uint8Array(4 + head.length);
    new DataView(data.buffer).setUint32(0, head.length);
    data.set(head, 4);
    socket.onmessage?.({ data: data.buffer } as MessageEvent);
    socket.onmessage?.({ data: data.buffer } as MessageEvent);
    await waitFor(() => expect(sent).toEqual(["ack", "full", "ack"]));
    expect(order).toEqual(["drawn, 0 sent"]);
    socket.onmessage?.({ data: JSON.stringify({ type: "closed", why: "A long reason" }) } as MessageEvent);
    socket.onclose?.({ reason: "A lo" } as CloseEvent);
    expect(onClose).toHaveBeenCalledWith("A long reason");
  });
});
