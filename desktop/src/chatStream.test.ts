import { describe, expect, it, vi } from "vitest";
import { ApiError, JarvisClient } from "./api";
import type { ChatStreamEvent } from "./types";

function session(id = "session") {
  return new Response(JSON.stringify({ session: id }));
}

function stream(...chunks: string[]) {
  const encoder = new TextEncoder();
  return new Response(new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  }), { headers: { "Content-Type": "application/x-ndjson" } });
}

describe("chatStream", () => {
  it("delivers split lines and resets in order and returns the final turn", async () => {
    const result = {
      heard: "Hello",
      reply: "Final reply",
      tools: ["web_search ok"],
      audio: null,
      more_audio: null,
      brain: { label: "Local" },
      seconds: 1,
    };
    const done = { type: "done", ...result };
    const fetcher = vi.fn()
      .mockResolvedValueOnce(session())
      .mockResolvedValueOnce(stream(
        '{"type":"text","text":"Pre',
        'amble"}\n{"type":"reset"}\n{"type":"text","text":"New draft"}\n',
        `${JSON.stringify(done)}\n`,
      ));
    const client = new JarvisClient("http://test", async () => "token", fetcher);
    const events: ChatStreamEvent[] = [];
    const drafts: string[] = [];
    let draft = "";

    await expect(client.chatStream("Hello", { speak: true, lang: "ta" }, (event) => {
      events.push(event);
      if (event.type === "text") draft += event.text;
      if (event.type === "reset") draft = "";
      drafts.push(draft);
    })).resolves.toEqual(result);

    expect(events).toEqual([
      { type: "text", text: "Preamble" },
      { type: "reset" },
      { type: "text", text: "New draft" },
      done,
    ]);
    expect(drafts.slice(0, 3)).toEqual(["Preamble", "", "New draft"]);
    expect(fetcher.mock.calls[1][0]).toBe("http://test/api/v1/chat/stream");
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({ text: "Hello", speak: true, lang: "ta" });
  });

  it("rejects an error event with ApiError", async () => {
    const event = { type: "error", error: "The brain is offline." };
    const fetcher = vi.fn().mockResolvedValueOnce(session())
      .mockResolvedValueOnce(stream(`${JSON.stringify(event)}\n`));
    const client = new JarvisClient("http://test", async () => "token", fetcher);
    const onEvent = vi.fn();
    const turn = client.chatStream("Hello", {}, onEvent);

    await expect(turn).rejects.toBeInstanceOf(ApiError);
    await expect(turn).rejects.toMatchObject({ message: event.error });
    expect(onEvent).toHaveBeenCalledWith(event);
  });

  it.each([false, true])("signs in only once after a 401 (second 401: %s)", async (unauthorizedAgain) => {
    const unauthorized = () => new Response('{"error":"Session expired."}', { status: 401 });
    const token = vi.fn(async () => "token");
    const fetcher = vi.fn()
      .mockResolvedValueOnce(session("old"))
      .mockResolvedValueOnce(unauthorized())
      .mockResolvedValueOnce(session("new"))
      .mockResolvedValueOnce(unauthorizedAgain ? unauthorized() : stream('{"type":"done","reply":"Ready."}\n'));
    const client = new JarvisClient("http://test", token, fetcher);
    const onEvent = vi.fn();
    const turn = client.chatStream("Hello", {}, onEvent);

    if (unauthorizedAgain) {
      await expect(turn).rejects.toMatchObject({ status: 401, message: "Session expired." });
      expect(onEvent).not.toHaveBeenCalled();
    } else {
      await expect(turn).resolves.toEqual({ reply: "Ready." });
      expect(onEvent).toHaveBeenCalledExactlyOnceWith({ type: "done", reply: "Ready." });
    }
    expect(token).toHaveBeenCalledTimes(2);
    expect(fetcher).toHaveBeenCalledTimes(4);
    expect(fetcher.mock.calls[1][1].headers.get("Authorization")).toBe("Bearer old");
    expect(fetcher.mock.calls[3][1].headers.get("Authorization")).toBe("Bearer new");
  });

  it("reads the response text when there is no body reader", async () => {
    const response = new Response();
    vi.spyOn(response, "text").mockResolvedValue('{"type":"done","reply":"Ready."}\n');
    const fetcher = vi.fn().mockResolvedValueOnce(session()).mockResolvedValueOnce(response);
    const client = new JarvisClient("http://test", async () => "token", fetcher);

    await expect(client.chatStream("Hello", {}, vi.fn())).resolves.toEqual({ reply: "Ready." });
  });
});
