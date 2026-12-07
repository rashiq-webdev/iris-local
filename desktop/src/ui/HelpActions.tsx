import { sectionFor } from "../help";
import type { HelpAction } from "../helpApi";
import type { Section } from "../nav";

/** Buttons for verified help actions. A button exists only when its screen is a real section of this app. */
export function ActionButtons({ actions, onNavigate, label }: {
  actions: Pick<HelpAction, "target" | "label">[]; onNavigate: (section: Section) => void; label?: string;
}) {
  const usable = actions.map((action) => ({ action, section: sectionFor(action) })).filter((item) => item.section);
  if (usable.length === 0) return null;
  return (
    <div className="help-actions" role="group" aria-label={label ?? "Open"}>
      {usable.map(({ action, section }, index) => (
        <button key={`${section}-${index}`} type="button" className="small-button help-action" onClick={() => onNavigate(section as Section)}>
          {action.label}
        </button>
      ))}
    </div>
  );
}
