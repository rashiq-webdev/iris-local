import { useEffect, useId, useState } from "react";
import { BRAND } from "../branding";

type DeepBrainToggleProps = {
  selected: boolean;
  onChange: (selected: boolean) => void;
  getStatus: () => Promise<{ running: boolean }>;
  onOpenModels?: () => void;
};

const slow = "Experimental and slower, especially on the first prompt.";
const startHint = "Start the deep brain in AI Hub > Brains to use Deep";

export function DeepBrainToggle({ selected, onChange, getStatus, onOpenModels }: DeepBrainToggleProps) {
  const descriptionId = useId();
  const hintId = `${descriptionId}-hint`;
  const [status, setStatus] = useState<"checking" | "running" | "stopped" | "unknown">("checking");

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    setStatus("checking");

    async function refresh() {
      try {
        const result = await getStatus();
        if (active) setStatus(result.running === true ? "running" : "stopped");
      } catch {
        if (active) setStatus("unknown");
      } finally {
        if (active) timer = setTimeout(refresh, 5000);
      }
    }

    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [getStatus]);

  const unavailable = status !== "running";
  // Deep was left ON (it is remembered for the session) and the deep brain is not running: every message would fail
  // with "The deep brain isn't running". Turn it off by itself, and never let a stopped deep brain keep it on.
  const stranded = selected && status === "stopped";
  useEffect(() => {
    if (stranded) onChange(false);
  }, [stranded, onChange]);
  const reasons = {
    checking: "Checking the deep brain.",
    running: "",
    stopped: "The deep brain isn't running.",
    unknown: "Couldn't check the deep brain.",
  };
  const description = unavailable ? `${reasons[status]} ${slow}` : slow;
  const describedBy = unavailable ? `${descriptionId} ${hintId}` : descriptionId;

  return (
    <>
      <span
        title={description}
        tabIndex={unavailable ? 0 : undefined}
        aria-label={unavailable ? "Deep" : undefined}
        aria-describedby={unavailable ? describedBy : undefined}
      >
        <button
          type="button"
          aria-pressed={selected}
          aria-describedby={describedBy}
          disabled={unavailable && !selected}
          onClick={() => onChange(!selected)}
        >
          Deep
        </button>
        <span id={descriptionId} hidden>{description}</span>
      </span>
      {unavailable && <span id={hintId}>{stranded ? `Deep was turned off: the deep brain isn't running, so ${BRAND.assistant} uses your normal model.` : startHint}</span>}
      {unavailable && onOpenModels && (
        <button type="button" onClick={onOpenModels}>
          Open Models
        </button>
      )}
    </>
  );
}
