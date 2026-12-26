import { useCallback, useEffect, useState } from "react";
import Loading from "../ui/Loading";
import type { ReactNode } from "react";
import type { JarvisClient } from "../api";
import { activateProfile, getBrains, resetProfile, setProfile } from "../brainProfiles";
import type { BrainProfile, BrainsView, ProfileName } from "../brainProfiles";
import { BRAND } from "../branding";

const ORDER: ProfileName[] = ["reflex", "lite", "voice", "balanced", "coding", "deep", "community", "custom"];
const TITLES: Record<ProfileName, string> = {
  reflex: "Reflex", lite: "Lite", voice: "Voice", balanced: "Balanced", coding: "Coding", deep: "Deep",
  community: "Community", custom: "Custom",
};
const message = (error: unknown) => error instanceof Error ? error.message : String(error);

function Chip({ children, tone = "" }: { children: ReactNode; tone?: string }) {
  return <span className="hub-chip" data-tone={tone}>{children}</span>;
}

function ProfileCard({ profile, view, active, busy, onSave, onActivate, onReset }: {
  profile: BrainProfile;
  view: BrainsView;
  active: boolean;
  busy: boolean;
  onSave: (config: object) => void;
  onActivate: () => void;
  onReset: () => void;
}) {
  const reflex = profile.name === "reflex";
  const title = TITLES[profile.name];
  const [model, setModel] = useState(profile.model ?? "");
  const [numCtx, setNumCtx] = useState(profile.num_ctx == null ? "" : String(profile.num_ctx));
  const [maxTokens, setMaxTokens] = useState(profile.max_tokens == null ? "" : String(profile.max_tokens));
  const [think, setThink] = useState(profile.think);
  useEffect(() => {
    setModel(profile.model ?? "");
    setNumCtx(profile.num_ctx == null ? "" : String(profile.num_ctx));
    setMaxTokens(profile.max_tokens == null ? "" : String(profile.max_tokens));
    setThink(profile.think);
  }, [profile]);
  const [low, high] = view.max_tokens_range;

  return (
    <article className="hub-card hub-profile" aria-label={`${title} profile`} data-active={active}>
      <div className="hub-between">
        <h3>{title}</h3>
        <span className="hub-wrap">
          {profile.experimental && <Chip tone="warn">Experimental</Chip>}
          {profile.chat_only_by_default && <Chip>Chat-only</Chip>}
          {active && <Chip tone="accent">Active</Chip>}
        </span>
      </div>
      <p>{profile.purpose}</p>
      {profile.experimental && (
        <small>Experimental: it can be unreliable, and {BRAND.assistant} gives it no tools unless you allow that for this exact
          model in Community Models.</small>
      )}
      {reflex ? (
        <small>No language model. Only the fixed commands run; anything else gets a short answer saying so.</small>
      ) : (
        <div className="hub-profile-fields">
          <label>Model
            <select value={model} onChange={(event) => setModel(event.target.value)}>
              <option value="">Default{profile.effective_model ? ` (${profile.effective_model})` : ""}</option>
              {view.installed.map((tag) => <option key={tag} value={tag}>{tag}</option>)}
            </select>
          </label>
          <label>Context
            <select value={numCtx} onChange={(event) => setNumCtx(event.target.value)}>
              <option value="">Follow Performance</option>
              {view.context_choices.map((n) => <option key={n} value={n}>{n} tokens</option>)}
            </select>
          </label>
          <label>Answer length
            <input type="number" min={low} max={high} placeholder="Follow Performance" value={maxTokens}
              onChange={(event) => setMaxTokens(event.target.value)} />
          </label>
          <label className="hub-check">
            <input type="checkbox" checked={think} onChange={(event) => setThink(event.target.checked)} /> Thinking
          </label>
        </div>
      )}
      {!profile.valid && profile.problem && <p className="hub-warning">{profile.problem}</p>}
      <div className="hub-toolbar">
        <span className="hub-wrap">
          {!reflex && (
            <button className="small-button" disabled={busy} onClick={() => onSave({
              model: model || null, num_ctx: numCtx ? Number(numCtx) : null,
              max_tokens: maxTokens ? Number(maxTokens) : null, think,
            })}>Save</button>
          )}
          <button className="small-button" disabled={busy || active} onClick={onActivate}>Activate</button>
          <button className="small-button" disabled={busy} onClick={onReset}>Reset</button>
        </span>
      </div>
    </article>
  );
}

/** The Brains tab's "Profiles" section: which model, context size and answer length each kind of request uses.
 *  Auto picks a profile per request; the rest are fixed choices. Nothing here gives a model tools. */
export default function BrainProfiles({ client }: { client: JarvisClient }) {
  const [view, setView] = useState<BrainsView | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setView(await getBrains(client));
      setError("");
    } catch (failure) {
      setError(message(failure));
    }
  }, [client]);
  useEffect(() => { void load(); }, [load]);

  async function run(work: () => Promise<BrainsView>) {
    setBusy(true);
    setError("");
    try {
      setView(await work());
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card hub-profiles" aria-label="Profiles">
      <h2>Profiles</h2>
      <p className="muted small">A profile is the model, context size and answer length for one kind of request.</p>
      {error && <p className="hub-error" role="alert">{error}</p>}
      {!view ? (!error && <Loading />) : (
        <>
          <div className="hub-card hub-auto" data-active={view.active === "auto"}>
            <div className="hub-between">
              <h3>Auto</h3>
              {view.active === "auto" && <Chip tone="accent">Active</Chip>}
            </div>
            <p>
              Auto chooses {view.auto.model ?? "no model"} ({TITLES[view.auto.profile]}) right now because {" "}
              {view.auto.reason.charAt(0).toLowerCase() + view.auto.reason.slice(1)}
            </p>
            <small>Auto picks a profile for each request. It never picks Community or Custom by itself.</small>
            <button className="small-button" disabled={busy || view.active === "auto"}
              onClick={() => void run(() => activateProfile(client, "auto"))}>Use Auto</button>
          </div>
          <div className="hub-list">
            {ORDER.filter((name) => view.profiles[name]).map((name) => (
              <ProfileCard key={name} profile={view.profiles[name]} view={view} busy={busy}
                active={view.active === name}
                onSave={(config) => void run(() => setProfile(client, name, config))}
                onActivate={() => void run(() => activateProfile(client, name))}
                onReset={() => void run(() => resetProfile(client, name))} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}
