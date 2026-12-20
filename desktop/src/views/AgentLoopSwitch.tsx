import { useEffect, useState } from "react";
import { agentState, setAgentEnabled } from "../agentApi";
import type { AgentState } from "../agentApi";
import type { JarvisClient } from "../api";
import { BRAND } from "../branding";
import { confirmAsk } from "../ui/ask";

/** Settings > General: the switch for autonomous mode (the "agent_loop" setting). Off by default. */
export default function AgentLoopSwitch({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<AgentState | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const value = await agentState(client);
        if (live) setStatus(value);
      } catch (failure) {
        if (live) setMessage(failure instanceof Error ? failure.message : String(failure));
      }
    })();
    return () => { live = false; };
  }, [client]);

  async function change(on: boolean) {
    if (on && !await confirmAsk(
      `Let ${BRAND.assistant} plan and carry out bigger, multi-step requests on its own? Each step still goes through the same permission checks, ` +
      "risky actions still ask you first, and you can pause or stop a task at any time in the AI workspace.",
      { title: "Autonomous mode", action: "Turn on" },
    )) return;
    try {
      const reply = await setAgentEnabled(client, on);
      setStatus({ enabled: reply.enabled, wired: reply.wired });
      setMessage(on ? "Autonomous mode is on." : "Autonomous mode is off.");
    } catch (failure) {
      setMessage(failure instanceof Error ? failure.message : String(failure));
    }
  }

  if (!status) return message ? <p className="settings-message" role="alert">{message}</p> : null;
  return (
    <section className="card">
      <h2>Autonomous mode</h2>
      <label className="option toggle settings-switch">
        <input type="checkbox" checked={status.enabled} onChange={(event) => void change(event.target.checked)} />
        <span>
          <strong>Work on bigger requests by itself</strong>
          <span className="muted small"> {BRAND.assistant} makes a plan for multi-step requests, runs it step by step and reports what is done and what is not. Off by default; turning it on needs this PC.</span>
        </span>
      </label>
      {status.enabled && !status.wired && (
        <p className="muted small">It is on, but the agent loop is not connected in this build yet, so nothing starts.</p>
      )}
      {message && <p className="settings-message" role="status">{message}</p>}
    </section>
  );
}
