import { useEffect, useState } from "react";
import Loading from "../ui/Loading";
import type { JarvisClient } from "../api";
import type { KeysStatus } from "../types";
import { confirmAsk } from "../ui/ask";
import { BRAND } from "../branding";

export default function Keys({ client }: { client: JarvisClient }) {
  const [status, setStatus] = useState<KeysStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    setStatus(null);
    setLoadError("");
    async function loadKeys() {
      try {
        const result = await client.keys();
        if (alive) setStatus(result);
      } catch (error) {
        if (alive) setLoadError(error instanceof Error ? error.message : String(error));
      }
    }
    void loadKeys();
    return () => { alive = false; };
  }, [client]);

  async function run(action: string, change: () => Promise<KeysStatus | undefined>) {
    setBusy(true);
    setActionErrors((errors) => ({ ...errors, [action]: "" }));
    try {
      const result = await change();
      if (result) setStatus(result);
    } catch (error) {
      setActionErrors((errors) => ({
        ...errors,
        [action]: error instanceof Error ? error.message : String(error),
      }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h2>Your keys</h2>
      <p className="muted">
        {BRAND.assistant} runs fully on this PC without any keys. Add your own key only if you want a cloud brain
        (any provider below) or Gemini voices. Keys stay in Windows Credential Manager on this PC and are never shown
        again. Saving a key does not turn a cloud brain on: choose that in Settings, Brain.
      </p>
      <div aria-live="polite">
        {loadError && <p className="error">{loadError}</p>}
        {!status && !loadError && <Loading />}
      </div>
      {status?.keys.map(({ name, label, stored, note }) => (
        <div className="note-row keys-row" key={name} role="group" aria-label={label}>
          <div>
            <strong>{label}</strong>{" "}
            <span className="muted" aria-live="polite">{stored ? "Stored" : "Not set"}</span>
            {note && <p className="muted small">{note}</p>}
          </div>
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              if (busy) return;
              const input = event.currentTarget.elements.namedItem("key") as HTMLInputElement;
              const value = input.value.trim();
              if (!value) return;
              input.value = "";
              void run(`${name}:set`, () => client.changeKeys({ action: "set", name, value }));
            }}
          >
            <input
              className="field"
              name="key"
              aria-label={`${label} API key`}
              type="password"
              autoComplete="off"
              spellCheck={false}
              required
              disabled={busy}
            />
            <button type="submit" disabled={busy}>{stored ? "Replace" : "Save"}</button>
            {stored && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void run(`${name}:remove`, async () => {
                  const confirmed = await confirmAsk(`Remove the stored ${label} key?`, {
                    title: "Remove API key",
                    action: "Remove",
                  });
                  if (confirmed) return client.changeKeys({ action: "remove", name });
                })}
              >
                Remove
              </button>
            )}
          </form>
          <div aria-live="polite">
            {actionErrors[`${name}:set`] && <p className="error">{actionErrors[`${name}:set`]}</p>}
            {actionErrors[`${name}:remove`] && <p className="error">{actionErrors[`${name}:remove`]}</p>}
          </div>
        </div>
      ))}
      {status && (
        <div className="note-row keys-row" role="group" aria-label="Claude endpoint">
          <div>
            <strong>Claude endpoint</strong>{" "}
            <span className="muted" aria-live="polite">{status.claude_endpoint || "Anthropic (direct)"}</span>
          </div>
          <form
            key={status.claude_endpoint}
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              if (busy) return;
              const input = event.currentTarget.elements.namedItem("endpoint") as HTMLInputElement;
              const url = input.value.trim();
              void run("endpoint:save", () => client.changeKeys({ action: "endpoint", url }));
            }}
          >
            <input
              className="field"
              name="endpoint"
              aria-label="Claude endpoint URL"
              type="text"
              defaultValue={status.claude_endpoint}
              disabled={busy}
            />
            <button type="submit" disabled={busy}>Save</button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void run("endpoint:direct", () => client.changeKeys({ action: "endpoint", url: "" }))}
            >
              Use Anthropic directly
            </button>
          </form>
          <div aria-live="polite">
            {actionErrors["endpoint:save"] && <p className="error">{actionErrors["endpoint:save"]}</p>}
            {actionErrors["endpoint:direct"] && <p className="error">{actionErrors["endpoint:direct"]}</p>}
          </div>
        </div>
      )}
      {status && (
        <div className="note-row keys-row" role="group" aria-label="Custom endpoint">
          <div>
            <strong>Custom endpoint</strong>{" "}
            <span className="muted" aria-live="polite">{status.custom_endpoint?.base_url || "Not set"}</span>
            <p className="muted small">
              An https address of an OpenAI-compatible service (public internet only; never an IP address or a local
              network). Your requests and the Custom endpoint key above are sent there once you pick it as the brain.
            </p>
          </div>
          <form
            key={`${status.custom_endpoint?.base_url}|${status.custom_endpoint?.model}|${status.custom_endpoint?.tools}`}
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              if (busy) return;
              const form = event.currentTarget.elements;
              const url = (form.namedItem("custom-url") as HTMLInputElement).value.trim();
              const model = (form.namedItem("custom-model") as HTMLInputElement).value.trim();
              const tools = (form.namedItem("custom-tools") as HTMLInputElement).checked;
              if (!url) return;
              void run("custom:save", async () => {
                const confirmed = await confirmAsk(
                  `${BRAND.assistant} will send your requests, and the Custom endpoint key, to ${url} when you choose it as the brain. Only use a service you trust.`,
                  { title: "Use this endpoint?", action: "Use it" },
                );
                if (confirmed) return client.changeKeys({ action: "custom_endpoint", url, model, tools, confirmed: true });
              });
            }}
          >
            <input className="field" name="custom-url" aria-label="Custom endpoint URL" type="text"
              placeholder="https://api.example.com/v1" defaultValue={status.custom_endpoint?.base_url ?? ""} disabled={busy} />
            <input className="field" name="custom-model" aria-label="Custom endpoint model" type="text"
              placeholder="model id" defaultValue={status.custom_endpoint?.model ?? ""} disabled={busy} />
            <label className="muted small">
              <input name="custom-tools" type="checkbox" defaultChecked={status.custom_endpoint?.tools ?? false} disabled={busy} />{" "}
              Supports tool calls
            </label>
            <button type="submit" disabled={busy}>Save</button>
            {status.custom_endpoint?.base_url && (
              <button type="button" disabled={busy}
                onClick={() => void run("custom:clear", () => client.changeKeys({ action: "custom_endpoint", url: "" }))}>
                Clear
              </button>
            )}
          </form>
          <div aria-live="polite">
            {actionErrors["custom:save"] && <p className="error">{actionErrors["custom:save"]}</p>}
            {actionErrors["custom:clear"] && <p className="error">{actionErrors["custom:clear"]}</p>}
          </div>
        </div>
      )}
    </section>
  );
}
