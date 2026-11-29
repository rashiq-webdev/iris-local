// Short, human times for the task center ("2 min ago", "in 30 s").

export function relative(seconds: number, now: number = Date.now() / 1000): string {
  const delta = Math.round(seconds - now);
  const size = Math.abs(delta);
  const text =
    size < 5 ? "now" : size < 60 ? `${size} s` : size < 3600 ? `${Math.round(size / 60)} min` : size < 86400
      ? `${Math.round(size / 3600)} h` : `${Math.round(size / 86400)} d`;
  if (text === "now") return "just now";
  return delta < 0 ? `${text} ago` : `in ${text}`;
}

export function clock(seconds: number): string {
  return new Date(seconds * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
