import { invoke } from "@tauri-apps/api/core";
import { useEffect, useState } from "react";
import { JarvisClient } from "../api";
import type { Status } from "../types";
import "./Compact.css";
import { BRAND } from "../branding";

export default function Compact({ client: providedClient }: { client?: JarvisClient }) {
  const [client] = useState(() => providedClient ?? new JarvisClient());
  const [attempt, setAttempt] = useState(0);
  const [signIn, setSignIn] = useState<"checking" | "ready" | "offline" | "failed">("checking");
  const [status, setStatus] = useState<Status | null>(null);
  const [text, setText] = useState("");
  const [reply, setReply] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [answering, setAnswering] = useState(false);
  const [error, setError] = useState("");
  const pending = status?.pending;

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | undefined;
    async function start() {
      try {
        await client.health();
      } catch {
        if (active) setSignIn("offline");
        return;
      }
      if (!active) return;
      try {
        await client.signIn();
        if (!active) return;
        unsubscribe = client.events(setStatus, (connected) => {
          if (!connected) setStatus(null);
        });
        setSignIn("ready");
      } catch {
        if (active) setSignIn("failed");
      }
    }
    void start();
    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [attempt, client]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.isComposing) {
        event.preventDefault();
        void invoke("hide_compact").catch(() => setError("Couldn't hide Quick ask."));
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  async function send() {
    const message = text.trim();
    if (!message || waiting || stopping || signIn !== "ready") return;
    setText("");
    setError("");
    setReply("");
    setWaiting(true);
    try {
      const result = await client.chatStream(message, { speak: false, lang: "en" }, (event) => {
        if (event.type === "text") setReply((current) => current + event.text);
        if (event.type === "reset") setReply("");
      });
      setReply(result.reply || result.note || result.ignored || "");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setWaiting(false);
    }
  }

  async function stop() {
    if (!waiting || stopping) return;
    setStopping(true);
    try {
      await client.stopChat();
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setStopping(false);
    }
  }

  async function decide(id: string, allow: boolean) {
    setAnswering(true);
    try {
      await client.approve(id, allow);
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setAnswering(false);
    }
  }

  return (
    <main className="compact">
      <header className="compact-header">
        <h1>Quick ask</h1>
        <button type="button" className="compact-link" onClick={() => {
          void invoke("show_main").catch(() => setError(`Couldn't open full ${BRAND.assistant}.`));
        }}>
          Open full {BRAND.assistant}
        </button>
      </header>
      {signIn === "checking" && <p role="status">Connecting to {BRAND.assistant}…</p>}
      {(signIn === "offline" || signIn === "failed") && (
        <div>
          <p role="status">{signIn === "offline" ? `${BRAND.assistant} isn't running on this PC.` : `Couldn't sign in to ${BRAND.assistant}.`}</p>
          <button type="button" onClick={() => { setSignIn("checking"); setAttempt((current) => current + 1); }}>
            Try again
          </button>
        </div>
      )}
      <div className="compact-reply" aria-live="polite">{reply || (waiting && !pending ? "Working…" : "")}</div>
      {pending && (
        <section className="compact-approval" aria-label="Approval required">
          <p>{BRAND.assistant} needs your approval</p>
          <p>{pending.summary}</p>
          <div className="row">
            <button type="button" className="primary" disabled={answering} onClick={() => void decide(pending.id, true)}>Allow</button>
            <button type="button" disabled={answering} onClick={() => void decide(pending.id, false)}>Deny</button>
          </div>
        </section>
      )}
      {error && <p role="alert">{error}</p>}
      <form className="compact-form" onSubmit={(event) => { event.preventDefault(); void send(); }}>
        <input
          type="text"
          aria-label={`Message ${BRAND.assistant}`}
          placeholder={`Message ${BRAND.assistant}`}
          value={text}
          onChange={(event) => setText(event.target.value)}
          disabled={signIn !== "ready"}
        />
        <button type="submit" className="primary" disabled={!text.trim() || waiting || stopping || signIn !== "ready"}>Send</button>
        {waiting && (
          <button type="button" disabled={stopping} onClick={() => void stop()}>Stop</button>
        )}
      </form>
    </main>
  );
}
