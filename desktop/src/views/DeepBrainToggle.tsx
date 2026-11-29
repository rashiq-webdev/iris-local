import { useEffect, useId, useState } from "react";

type DeepBrainToggleProps = {
  selected: boolean;
  onChange: (selected: boolean) => void;
  getStatus: () => Promise<{ running: boolean }>;
};

const slow = "Experimental and slower, especially on the first prompt.";

export function DeepBrainToggle({ selected, onChange, getStatus }: DeepBrainToggleProps) {
  const descriptionId = useId();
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
  const reasons = {
    checking: "Checking the deep brain.",
    running: "",
    stopped: "The deep brain isn't running. Start it in Models.",
    unknown: "Couldn't check the deep brain.",
  };
  const description = unavailable ? `${reasons[status]} ${slow}` : slow;

  return (
    <span
      title={description}
      tabIndex={unavailable ? 0 : undefined}
      aria-label={unavailable ? "Deep" : undefined}
      aria-describedby={unavailable ? descriptionId : undefined}
    >
      <button
        type="button"
        aria-pressed={selected}
        aria-describedby={descriptionId}
        disabled={unavailable}
        onClick={() => onChange(!selected)}
      >
        Deep
      </button>
      <span id={descriptionId} hidden>{description}</span>
    </span>
  );
}
