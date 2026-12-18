// Confirmation pill logic (no DOM): reads the server's pending pills (jarvis_core/pill.py) and picks the one to show.
// The server has already checked everything; this re-checks the shape and never shows what it does not recognise.
export interface Pill {
  id: string;
  seq: number;
  summary: string;
  seconds: number;
  at: number;
  left: number;
  outcome: "pending" | "now" | "cancelled" | "expired";
  proceeds: boolean;
}

export interface PillFeed {
  cursor: number;
  now: number;
  pills: unknown[];
}

export type PillTap = "now" | "cancel";

const OUTCOMES = ["pending", "now", "cancelled", "expired"];

/** The pill when it has every field the card needs; otherwise null. */
export function readPill(raw: unknown): Pill | null {
  if (typeof raw !== "object" || raw === null) return null;
  const row = raw as Record<string, unknown>;
  if (typeof row.id !== "string" || !row.id || typeof row.summary !== "string" || !row.summary.trim()) return null;
  if (typeof row.outcome !== "string" || !OUTCOMES.includes(row.outcome)) return null;
  for (const name of ["seq", "seconds", "at", "left"]) {
    if (typeof row[name] !== "number" || !Number.isFinite(row[name] as number)) return null;
  }
  const seconds = Math.min(Math.max(row.seconds as number, 1), 30);
  return {
    id: row.id,
    seq: row.seq as number,
    summary: row.summary.slice(0, 160),
    seconds,
    at: row.at as number,
    left: Math.min(Math.max(row.left as number, 0), seconds),
    outcome: row.outcome as Pill["outcome"],
    proceeds: row.proceeds === true,
  };
}

/** Pills in this feed that are still waiting, oldest first. */
export function pendingPills(feed: PillFeed | null | undefined): Pill[] {
  return (feed?.pills ?? []).map(readPill).filter((pill): pill is Pill => pill !== null && pill.outcome === "pending");
}

/** Seconds left on a pill, counted on this window's clock from when it was first seen (the two clocks need not agree). */
export function secondsLeft(pill: Pill, seenAtMs: number, nowMs: number): number {
  return Math.max(0, pill.left - (nowMs - seenAtMs) / 1000);
}

/** The whole seconds to show ("5", "4", ... "1"): a pill with a fraction of a second left still reads "1". */
export function shownSeconds(left: number): number {
  return Math.max(0, Math.ceil(left - 1e-9));
}

/** Enter is ignored for this long after the pill window gains focus, so a key the owner was already pressing for
 *  another app can never approve an action. Esc and the buttons work at once. */
export const ARM_MS = 500;
