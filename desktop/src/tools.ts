const TOOL_LABELS = new Map([
  ["web_search", "Searched the web"],
  ["read_webpage", "Read a web page"],
  ["open_app", "Opened an app"],
  ["system_overview", "Checked the PC"],
  ["top_processes", "Listed busy programs"],
  ["play_on_youtube", "Played on YouTube"],
]);

export function describeTool(raw: string): {
  name: string;
  label: string;
  outcome: "ok" | "failed";
} {
  const [name = "", result] = raw.trim().split(/\s+/);
  const words = name.replace(/_/g, " ");
  const label = TOOL_LABELS.get(name) ?? words.charAt(0).toUpperCase() + words.slice(1);

  return { name, label, outcome: result === "ok" ? "ok" : "failed" };
}
