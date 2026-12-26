import "./Developer.css";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { AgentPrompt, ClaudeSession, CodexSession, DevProcess, Status } from "../types";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function Prompt({ prompt, client }: { prompt: AgentPrompt; client: JarvisClient }) {
  const [picks, setPicks] = useState<Record<string, string[]>>({});
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  async function send(answer: Parameters<JarvisClient["answerAgent"]>[1]) {
    setSending(true);
    setError("");
    try {
      await client.answerAgent(prompt.id, answer);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setSending(false);
    }
  }

  const questions = prompt.questions ?? [];
  const complete = questions.every((question) => (picks[question.question] ?? []).length > 0);

  return (
    <article className="card prompt">
      <header>
        <strong>{prompt.agent || "Claude Code"}</strong>
        <span className="muted small">
          {prompt.project} {prompt.tool && `· ${prompt.tool}`}
        </span>
      </header>
      {prompt.action && <pre className="summary">{prompt.action}</pre>}
      {prompt.kind === "plan" && prompt.plan && <pre className="summary plan">{prompt.plan}</pre>}
      {prompt.kind === "question" ? (
        <>
          {questions.map((question) => (
            <fieldset key={question.question} className="question">
              <legend>{question.question}</legend>
              {(question.options ?? []).map((option) => {
                const chosen = picks[question.question] ?? [];
                const on = chosen.includes(option.label);
                return (
                  <label key={option.label} className="choice">
                    <input
                      type={question.multiSelect ? "checkbox" : "radio"}
                      name={`${prompt.id}-${question.question}`}
                      checked={on}
                      onChange={() =>
                        setPicks({
                          ...picks,
                          [question.question]: question.multiSelect
                            ? on
                              ? chosen.filter((label) => label !== option.label)
                              : [...chosen, option.label]
                            : [option.label],
                        })
                      }
                    />
                    <span>
                      {option.label}
                      {option.description && <span className="muted small"> — {option.description}</span>}
                    </span>
                  </label>
                );
              })}
            </fieldset>
          ))}
          <button className="primary" disabled={!complete || sending} onClick={() => void send({ answers: picks })}>
            Send answers
          </button>
        </>
      ) : (
        <>
          <input
            className="note"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional note to Claude (sent with your choice)"
            maxLength={1000}
          />
          <div className="row wrap">
            {prompt.options.map((option) => (
              <button
                key={option.id}
                className={option.id === "allow" ? "primary" : option.id === "deny" ? "danger" : ""}
                disabled={sending}
                onClick={() => void send({ decision: option.id, message: note })}
              >
                {option.label}
              </button>
            ))}
          </div>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </article>
  );
}

function SessionRow({ row, client }: { row: ClaudeSession; client: JarvisClient }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState("");
  const [choice, setChoice] = useState(false);

  async function send(idle: "" | "wait" | "copy" = "") {
    const body = text.trim();
    if (!body) return;
    if (!idle && !await confirmAsk(`Send to Claude Code (${row.project || row.session}):\n\n${body}`)) return;
    try {
      const reply = await client.claudeSend(row.session, body, idle);
      if (reply.needs_choice) {
        setChoice(true);
        setResult("This session is idle. Deliver the message when it next replies, or continue now as a copy?");
        return;
      }
      setChoice(false);
      setText("");
      setResult(reply.delivery || "Sent.");
    } catch (failure) {
      setResult(message(failure));
    }
  }

  return (
    <li className="session">
      <div className="session-head">
        <strong>{row.name || row.project || row.session}</strong>
        <span className={`state ${row.state}`}>{row.state.replace("_", " ")}</span>
      </div>
      {(row.needs || row.detail || row.tool) && <p className="muted small">{row.needs || row.detail || row.tool}</p>}
      <div className="row">
        <input value={text} onChange={(event) => setText(event.target.value)} placeholder="Message" aria-label={`Message ${row.name || row.project || "this session"}`} maxLength={2000} />
        <button disabled={!text.trim()} onClick={() => void send()}>
          Send
        </button>
      </div>
      {choice && (
        <div className="row">
          <button onClick={() => void send("wait")}>Deliver when it replies</button>
          <button onClick={() => void send("copy")}>Continue now as a copy</button>
        </div>
      )}
      {result && <p className="muted small">{result}</p>}
    </li>
  );
}

function CodexRow({ row, client }: { row: CodexSession; client: JarvisClient }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState("");
  return (
    <li className="session">
      <div className="session-head">
        <strong>{row.project || row.session.slice(0, 8)}</strong>
        <span className={`state ${row.state}`}>{row.state.replace("_", " ")}</span>
      </div>
      {(row.needs || row.step || row.request) && <p className="muted small">{row.needs || row.step || row.request}</p>}
      <div className="row">
        <input value={text} onChange={(event) => setText(event.target.value)} placeholder="Message" aria-label={`Message Codex ${row.project || "session"}`} maxLength={4000} />
        <button
          disabled={!text.trim()}
          onClick={async () => {
            if (!await confirmAsk(`Send to Codex (${row.project || "session"}):\n\n${text.trim()}`)) return;
            try {
              await client.codexSend(row.session, text.trim());
              setText("");
              setResult("Sent.");
            } catch (failure) {
              setResult(message(failure));
            }
          }}
        >
          Send
        </button>
      </div>
      {result && <p className="muted small">{result}</p>}
    </li>
  );
}

export default function Developer({ client, status, visible }: { client: JarvisClient; status: Status | null; visible: boolean }) {
  const [processes, setProcesses] = useState<DevProcess[]>([]);
  const [output, setOutput] = useState<{ name: string; text: string } | null>(null);
  const [task, setTask] = useState("");
  const [note, setNote] = useState("");

  async function refresh() {
    try {
      setProcesses(await client.devProcesses());
      if (output) setOutput({ name: output.name, text: (await client.devOutput(output.name)).output });
    } catch {
      /* shown as an empty list; the connection badge says if Jarvis is unreachable */
    }
  }

  useEffect(() => {
    if (!visible) return;
    void refresh();
    const timer = setInterval(() => void refresh(), 4000);
    return () => clearInterval(timer);
  }, [visible, output?.name]);

  const prompts = status?.claude_approvals ?? [];
  const claude = (status?.claude_code ?? []).filter((row) => row.state !== "closed");
  const codex = status?.codex ?? [];

  return (
    <div className="developer">
      <header className="topbar">
        <div>
          <h1>Developer</h1>
          <p className="muted">Your coding agents and the processes {BRAND.assistant} started. Every send asks you first.</p>
        </div>
      </header>

      {prompts.length > 0 && (
        <section>
          <h2>Waiting for you</h2>
          <div className="prompts">
            {prompts.map((prompt) => (
              <Prompt key={prompt.id} prompt={prompt} client={client} />
            ))}
          </div>
        </section>
      )}

      <div className="grid">
        <section className="card">
          <h2>Claude Code</h2>
          {claude.length === 0 ? <p className="muted">No sessions open.</p> : (
            <ul className="session-list">{claude.map((row) => <SessionRow key={row.session_id} row={row} client={client} />)}</ul>
          )}
          <div className="new-task">
            <textarea value={task} onChange={(event) => setTask(event.target.value)} rows={2} maxLength={3000}
              placeholder={`New Claude Code task in the ${BRAND.assistant} project`} />
            <button
              disabled={!task.trim()}
              onClick={async () => {
                if (!await confirmAsk(`Start a new Claude Code task:\n\n${task.trim()}`)) return;
                try {
                  const result = await client.claudeStart(task.trim());
                  setNote(result.ok ? "Started." : result.error ?? "Not started.");
                  if (result.ok) setTask("");
                } catch (failure) {
                  setNote(message(failure));
                }
              }}
            >
              Start task
            </button>
            {note && <p className="muted small">{note}</p>}
          </div>
        </section>

        <section className="card">
          <h2>Codex</h2>
          {codex.length === 0 ? <p className="muted">No Codex sessions.</p> : (
            <ul className="session-list">{codex.map((row) => <CodexRow key={row.session} row={row} client={client} />)}</ul>
          )}
        </section>

        <section className="card">
          <h2>Processes</h2>
          {processes.length === 0 ? (
            <p className="muted">None. Ask {BRAND.assistant} in Chat to start a dev server; it asks you first.</p>
          ) : (
            <ul className="session-list">
              {processes.map((item) => (
                <li key={item.name} className="session">
                  <div className="session-head">
                    <strong>{item.name}</strong>
                    <span className={item.running ? "state working" : "state"}>{item.running ? "running" : "stopped"}</span>
                  </div>
                  <code className="small">{item.command}</code>
                  <div className="row">
                    <button onClick={async () => setOutput({ name: item.name, text: (await client.devOutput(item.name)).output })}>
                      Output
                    </button>
                    <button
                      className="danger"
                      onClick={async () => {
                        if (!await confirmAsk(`Stop ${item.name}?`)) return;
                        await client.devStop(item.name).catch(() => undefined);
                        void refresh();
                      }}
                    >
                      {item.running ? "Stop" : "Remove"}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {output && (
            <>
              <div className="row spread">
                <span className="muted small">Output of {output.name} (secrets hidden)</span>
                <button onClick={() => setOutput(null)}>Close</button>
              </div>
              <pre className="summary output">{output.text || "(nothing yet)"}</pre>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
