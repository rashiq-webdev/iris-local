// The fixed registry of guided-tour anchors: the ONLY elements a tour may point at. Each id is a `data-tour="<id>"`
// attribute on a real element of this app. It mirrors jarvis_core/help_registry.py TOUR_ANCHORS (a test compares both and
// the data-tour attributes in the sources). A tour step from the server can never carry a selector: an id that is not in
// this list resolves to nothing and the step is shown without a highlight.
export const TOUR_ANCHORS = [
  "nav-overview", "nav-chat", "nav-devices", "nav-help",
  "overview-ask", "overview-quick", "overview-stop",
  "chat-input", "chat-mic", "chat-send",
  "devices-pair", "devices-privacy", "devices-privacy-toggle",
] as const;
export type TourAnchor = (typeof TOUR_ANCHORS)[number];

const known = new Set<string>(TOUR_ANCHORS);

export function isTourAnchor(id: unknown): id is TourAnchor {
  return typeof id === "string" && known.has(id);
}

/** The visible element for a registered anchor, or null (unknown id, or the element is not on screen right now). */
export function findAnchor(id: unknown, root: ParentNode = document): HTMLElement | null {
  if (!isTourAnchor(id)) return null;
  for (const element of Array.from(root.querySelectorAll<HTMLElement>(`[data-tour="${id}"]`))) {
    if (element.offsetParent !== null || element.getClientRects().length > 0) return element;
  }
  return null;
}
