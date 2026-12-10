import { useState } from "react";
import { savedReducedMotion, savedTheme, setReducedMotion, setTheme, THEMES, type Theme } from "../theme";

/** Theme and motion for this app on this PC (docs/product/DESIGN_SYSTEM.md). */
export default function Appearance() {
  const [theme, chooseTheme] = useState<Theme>(savedTheme());
  const [reduced, chooseReduced] = useState(savedReducedMotion());

  return (
    <section className="card">
      <h2>Appearance</h2>
      <div className="choice-row" role="radiogroup" aria-label="Theme">
        {THEMES.map((item) => (
          <label key={item.id} className={item.id === theme ? "choice selected" : "choice"}>
            <input
              type="radio"
              name="theme"
              checked={item.id === theme}
              onChange={() => {
                chooseTheme(item.id);
                setTheme(item.id);
              }}
            />
            <span className={`swatch swatch-${item.id}`} aria-hidden="true" />
            {item.label}
          </label>
        ))}
      </div>
      <label className="option toggle settings-switch">
        <input
          type="checkbox"
          checked={reduced}
          onChange={(event) => {
            chooseReduced(event.target.checked);
            setReducedMotion(event.target.checked);
          }}
        />
        <span><strong>Reduce motion</strong><span className="muted small"> Also follows the Windows animation setting.</span></span>
      </label>
    </section>
  );
}
