"use client";

import { useState } from "react";
import { FEATURES, STATE_LABEL } from "../features";
import Chip from "../components/Chip";

const AREAS = ["All", "Intelligence", "Connect", "Privacy", "Productivity"] as const;

export default function FeatureGrid() {
  const [area, setArea] = useState<(typeof AREAS)[number]>("All");
  const shown = FEATURES.filter((feature) => area === "All" || feature.area === area);
  return (
    <>
      <div className="mt-8 flex flex-wrap items-center justify-between gap-4 border-b border-line pb-5">
        <div role="group" aria-label="Filter by area" className="flex flex-wrap gap-1 rounded-lg border border-line bg-panel p-1">
          {AREAS.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={area === name}
              onClick={() => setArea(name)}
              className={`cursor-pointer rounded-md px-3 py-1.5 text-sm ${area === name ? "bg-panel-2 text-text" : "text-muted hover:text-text"}`}
            >
              {name}
            </button>
          ))}
        </div>
        <ul aria-label="Status legend" className="flex flex-wrap gap-2">
          {(["verified", "experimental", "coming"] as const).map((state) => (
            <li key={state}><span className={`chip chip-${state}`}>{STATE_LABEL[state]}</span></li>
          ))}
        </ul>
      </div>
      <p className="sr-only" aria-live="polite">{shown.length} features shown</p>
      <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((feature) => (
          <li key={feature.title} className="card flex flex-col">
            <div className="flex items-start justify-between gap-3">
              <h2 className="text-lg font-semibold leading-snug">{feature.title}</h2>
              <Chip state={feature.state} />
            </div>
            <p className="mt-2 text-muted">{feature.text}</p>
            <p className="mt-auto break-words border-t border-line pt-3 font-mono text-xs text-muted">
              Evidence: {feature.evidence.join(" / ")}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}
