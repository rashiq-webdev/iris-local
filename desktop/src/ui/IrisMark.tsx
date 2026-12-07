import { useId } from "react";

// The Iris mark (owner-approved art, brand/iris/iris-mark.svg and iris-mark-small.svg). Full colour, no
// currentColor: the gradient is the logo. "full" has the glow and the aperture blades; "small" is the simplified
// drawing for 48 px and below. Path data is checked against the SVG masters by tests/test_iris_logo_assets.py.
export const EYE_PATH = "M 36 256 C 108 124, 200 100, 256 100 C 312 100, 404 124, 476 256 C 404 388, 312 412, 256 412 C 200 412, 108 388, 36 256 Z";
export const BLADE_PATHS = [
  "M 256 138 C 296 156, 316 196, 304 228",
  "M 358 197 C 362 241, 338 278, 304 284",
  "M 358 315 C 322 340, 278 338, 256 312",
  "M 256 374 C 216 356, 196 316, 208 284",
  "M 154 315 C 150 271, 174 234, 208 228",
  "M 154 197 C 190 172, 234 174, 256 200",
];

export default function IrisMark({ size = 20, variant = "small", className }: { size?: number; variant?: "full" | "small"; className?: string }) {
  const id = useId().replace(/:/g, "");
  const eye = `iris-eye-${id}`;
  const blade = `iris-blade-${id}`;
  const glow = `iris-glow-${id}`;
  const soft = `iris-soft-${id}`;
  const common = { width: size, height: size, viewBox: "0 0 512 512", "aria-hidden": true, focusable: false, className } as const;
  if (variant === "small") {
    return (
      <svg {...common} data-variant="small">
        <defs>
          <linearGradient id={eye} x1="28" y1="256" x2="484" y2="256" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#22D3EE" />
            <stop offset="55%" stopColor="#818CF8" />
            <stop offset="100%" stopColor="#C084FC" />
          </linearGradient>
        </defs>
        <path d="M 36 256 C 108 124, 200 100, 256 100 C 312 100, 404 124, 476 256 C 404 388, 312 412, 256 412 C 200 412, 108 388, 36 256 Z" fill="none" stroke={`url(#${eye})`} strokeWidth="28" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="256" cy="256" r="112" fill="none" stroke="#818CF8" strokeWidth="18" />
        <circle cx="256" cy="256" r="52" fill="none" stroke="#22D3EE" strokeWidth="22" />
        <circle cx="256" cy="256" r="20" fill="#22D3EE" />
      </svg>
    );
  }
  return (
    <svg {...common} data-variant="full">
      <defs>
        <linearGradient id={eye} x1="28" y1="256" x2="484" y2="256" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#22D3EE" />
          <stop offset="52%" stopColor="#818CF8" />
          <stop offset="100%" stopColor="#C084FC" />
        </linearGradient>
        <linearGradient id={blade} x1="140" y1="140" x2="372" y2="372" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#818CF8" />
          <stop offset="100%" stopColor="#C084FC" />
        </linearGradient>
        <radialGradient id={glow} cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#22D3EE" stopOpacity="0.32" />
          <stop offset="55%" stopColor="#22D3EE" stopOpacity="0.08" />
          <stop offset="100%" stopColor="#22D3EE" stopOpacity="0" />
        </radialGradient>
        <filter id={soft} x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="8" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>
      <circle cx="256" cy="256" r="148" fill={`url(#${glow})`} />
      <path d={EYE_PATH} fill="none" stroke={`url(#${eye})`} strokeWidth="18" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="256" cy="256" r="118" fill="none" stroke={`url(#${blade})`} strokeWidth="10" strokeOpacity="0.9" />
      <circle cx="256" cy="256" r="68" fill="none" stroke={`url(#${blade})`} strokeWidth="8" strokeOpacity="0.75" />
      <g fill="none" stroke={`url(#${blade})`} strokeWidth="10" strokeLinecap="round">
        {BLADE_PATHS.map((d) => (
          <path key={d} d={d} />
        ))}
      </g>
      <circle cx="256" cy="256" r="46" fill="none" stroke="#22D3EE" strokeWidth="12" filter={`url(#${soft})`} />
      <circle cx="256" cy="256" r="18" fill="#22D3EE" filter={`url(#${soft})`} />
    </svg>
  );
}
