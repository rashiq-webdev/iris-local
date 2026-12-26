/** Something is on its way: the words say what, and the soft lines below hold its place so the page does not jump when it arrives. */
export default function Loading({ label = "Loading…", lines = 3, className = "", announce = false }: {
  label?: string; lines?: number; className?: string; announce?: boolean;   // announce: a whole screen is waiting, so say it aloud
}) {
  return (
    <div className={`loading ${className}`.trim()}>
      <p role={announce ? "status" : undefined}>{label}</p>
      {Array.from({ length: lines }, (_, index) => <span key={index} className="loading-line" aria-hidden="true" />)}
    </div>
  );
}
