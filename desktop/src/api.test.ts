import { describe, expect, it } from "vitest";
import { ApiError, JarvisClient } from "./api";

type Call = { url: string; init?: RequestInit };

function fakeServer(routes: Record<string, (init?: RequestInit) => { status: number; body: unknown }>) {
  const calls: Call[] = [];
  const fetcher = async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const path = url.replace("http://127.0.0.1:8765", "");
    const handler = routes[path];
    const { status, body } = handler ? handler(init) : { status: 404, body: { error: "no route" } };
    return new Response(JSON.stringify(body), { status });
  };
  return { calls, fetcher };
}

describe("JarvisClient", () => {
  it("trades the local token for a session and sends it as a bearer header", async () => {
    let sessions = 0;
    const { calls, fetcher } = fakeServer({
      "/api/v1/session": (init) => {
        expect(JSON.parse(String(init?.body))).toEqual({ token: "local-token" });
        sessions += 1;
        return { status: 200, body: { session: `s${sessions}` } };
      },
      "/api/v1/status": () => ({ status: 200, body: { busy: false, steps: [], paused: false, mode: "assistant" } }),
    });
    const client = new JarvisClient(undefined, async () => "local-token", fetcher);
    const status = await client.status();
    expect(status.mode).toBe("assistant");
    const headers = new Headers(calls[1].init?.headers);
    expect(headers.get("Authorization")).toBe("Bearer s1");
    expect(calls.some((call) => call.url.includes("local-token"))).toBe(false); // never in a URL
  });

  it("signs in again once when the session expired, then gives up", async () => {
    let statusCalls = 0;
    const { fetcher } = fakeServer({
      "/api/v1/session": () => ({ status: 200, body: { session: "fresh" } }),
      "/api/v1/status": () => {
        statusCalls += 1;
        return { status: 401, body: { error: "Not signed in." } };
      },
    });
    const client = new JarvisClient(undefined, async () => "t", fetcher);
    await expect(client.status()).rejects.toBeInstanceOf(ApiError);
    expect(statusCalls).toBe(2);
  });

  it("reports the server's reason when sign-in is refused", async () => {
    const { fetcher } = fakeServer({
      "/api/v1/session": () => ({ status: 403, body: { error: "The desktop sign-in only works on the PC itself." } }),
    });
    const client = new JarvisClient(undefined, async () => "t", fetcher);
    await expect(client.signIn()).rejects.toThrow("only works on the PC itself");
    expect(client.signedIn).toBe(false);
  });

  it("sends approvals with the exact id and answer", async () => {
    const { calls, fetcher } = fakeServer({
      "/api/v1/session": () => ({ status: 200, body: { session: "s" } }),
      "/api/v1/approve": () => ({ status: 200, body: { ok: true } }),
    });
    const client = new JarvisClient(undefined, async () => "t", fetcher);
    await client.approve("abc123", false);
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({ id: "abc123", allow: false });
  });

  it("sends coding-agent actions with the user's confirmation and the exact choice", async () => {
    const { calls, fetcher } = fakeServer({
      "/api/v1/session": () => ({ status: 200, body: { session: "s" } }),
      "/api/v1/claude/send": () => ({ status: 200, body: { ok: true } }),
      "/api/v1/agents/answer": () => ({ status: 200, body: { ok: true } }),
    });
    const client = new JarvisClient(undefined, async () => "t", fetcher);
    await client.claudeSend("c4a56bd2", "run the tests", "wait");
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({
      session: "c4a56bd2", message: "run the tests", idle_action: "wait", confirmed: true,
    });
    await client.answerAgent("f".repeat(32), { decision: "deny", message: "not now" });
    expect(JSON.parse(String(calls[2].init?.body))).toEqual({ id: "f".repeat(32), decision: "deny", message: "not now" });
  });
});
