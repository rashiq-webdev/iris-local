// Guide mode overlay logic (no DOM): turns the server's guide events into shapes to draw. The server has already
// checked every event (jarvis_core/guide.py); this re-checks the shape of what it receives and never draws anything
// it does not recognise.
export type CompanionState = "idle" | "listening" | "working" | "done";
export const COMPANION_STATES: CompanionState[] = ["idle", "listening", "working", "done"];
export const MAX_SHAPES = 12;

export interface GuideEvent {
  seq: number;
  at: number;
  ttl: number;
  verb: "point" | "circle" | "arrow" | "highlight" | "clear";
  label?: string;
  x?: number;
  y?: number;
  r?: number;
  w?: number;
  h?: number;
  x1?: number;
  y1?: number;
  x2?: number;
  y2?: number;
}

export interface GuideFeed {
  overlay: boolean;
  cursor: number;
  state: string;
  now: number;
  events: unknown[];
}

export interface Origin {
  x: number;
  y: number;
  scale: number;
}

export interface Shape {
  id: number;
  kind: "point" | "circle" | "arrow" | "highlight";
  label: string;
  expires: number;
  x: number;
  y: number;
  r?: number;
  w?: number;
  h?: number;
  x2?: number;
  y2?: number;
}

const NUMBER_FIELDS: Record<string, string[]> = {
  point: ["x", "y"],
  circle: ["x", "y", "r"],
  arrow: ["x1", "y1", "x2", "y2"],
  highlight: ["x", "y", "w", "h"],
  clear: [],
};

/** The event when it has the fields its verb needs; otherwise null. */
export function readEvent(raw: unknown): GuideEvent | null {
  if (typeof raw !== "object" || raw === null) return null;
  const event = raw as Record<string, unknown>;
  const needed = typeof event.verb === "string" ? NUMBER_FIELDS[event.verb] : undefined;
  if (!needed || typeof event.seq !== "number" || typeof event.at !== "number") return null;
  if (!needed.every((name) => typeof event[name] === "number" && Number.isFinite(event[name] as number))) return null;
  const ttl = typeof event.ttl === "number" && event.ttl > 0 ? Math.min(event.ttl, 120) : 20;
  const label = typeof event.label === "string" ? event.label.slice(0, 60) : "";
  return { ...(event as unknown as GuideEvent), ttl, label };
}

/** Screen pixels (server) to this window's CSS pixels. */
export function toLocal(px: number, py: number, origin: Origin): { x: number; y: number } {
  const scale = origin.scale > 0 ? origin.scale : 1;
  return { x: (px - origin.x) / scale, y: (py - origin.y) / scale };
}

/** Apply new events to the shapes on screen: a clear empties them, the newest MAX_SHAPES stay, expired ones go. */
export function applyEvents(shapes: Shape[], events: unknown[], origin: Origin, now: number): Shape[] {
  let next = shapes.filter((shape) => shape.expires > now);
  for (const raw of events) {
    const event = readEvent(raw);
    if (!event) continue;
    if (event.verb === "clear") {
      next = [];
      continue;
    }
    const expires = event.at + event.ttl;
    if (expires <= now) continue;
    const base = { id: event.seq, label: event.label ?? "", expires };
    if (event.verb === "arrow") {
      const from = toLocal(event.x1!, event.y1!, origin);
      const to = toLocal(event.x2!, event.y2!, origin);
      next.push({ ...base, kind: "arrow", x: from.x, y: from.y, x2: to.x, y2: to.y });
    } else {
      const at = toLocal(event.x!, event.y!, origin);
      const scale = origin.scale > 0 ? origin.scale : 1;
      next.push({
        ...base,
        kind: event.verb,
        x: at.x,
        y: at.y,
        ...(event.verb === "circle" ? { r: event.r! / scale } : {}),
        ...(event.verb === "highlight" ? { w: event.w! / scale, h: event.h! / scale } : {}),
      });
    }
  }
  return next.slice(-MAX_SHAPES);
}

export function companionState(value: string): CompanionState {
  return (COMPANION_STATES as string[]).includes(value) ? (value as CompanionState) : "idle";
}

/** The arrowhead's two barbs for a line ending at (x2, y2). */
export function arrowHead(x1: number, y1: number, x2: number, y2: number, size = 14): [number, number, number, number] {
  const angle = Math.atan2(y2 - y1, x2 - x1);
  const spread = Math.PI / 7;
  return [
    x2 - size * Math.cos(angle - spread), y2 - size * Math.sin(angle - spread),
    x2 - size * Math.cos(angle + spread), y2 - size * Math.sin(angle + spread),
  ];
}
