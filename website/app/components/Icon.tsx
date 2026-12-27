/** Small line icons, drawn here so nothing is loaded from elsewhere. Always decoration: the words next to them say it. */
const PATHS = {
  chip: "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
  mic: "M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  hand: "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6zM9 12l2 2 4-4",
  phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2",
  gauge: "M4 18a9 9 0 1 1 16 0M12 14l4-5",
  screenOff: "M4 5h16v11H4zM9 20h6M12 16v4M4 3l16 16",
  pc: "M4 5h16v11H4zM9 20h6M12 16v4",
  cloudOff: "M7 18h10a4 4 0 0 0 .7-7.9A6 6 0 0 0 9 7M6.5 10.2A4 4 0 0 0 7 18M4 4l16 16",
  link: "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
  download: "M12 4v11M7 11l5 5 5-5M5 20h14",
  warn: "M12 4l9 16H3zM12 10v4M12 17v.5",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
} as const;

export type IconName = keyof typeof PATHS;

export default function Icon({ name, className = "h-5 w-5" }: { name: IconName; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"
      className={`shrink-0 ${className}`}>
      <path d={PATHS[name]} />
    </svg>
  );
}
