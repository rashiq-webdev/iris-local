import { useEffect, useMemo, useRef, useState } from "react";
import { setTheme, THEMES } from "./theme";
import { BRAND } from "./branding";

export type Section =
  | "overview" | "chat" | "jarvis-live" | "ai-hub" | "models" | "memory" | "devices" | "files" | "phone" | "notifications" | "companion" | "tasks" | "developer"
  | "security" | "settings" | "help";

export interface SectionInfo {
  id: Section;
  label: string;
  icon: string;
  keywords: string;
}

export const GROUPS: { id: string; label: string; sections: SectionInfo[] }[] = [
  { id: "home", label: "Home", sections: [
    { id: "overview", label: "Overview", icon: "M3.5 3.5h7v9h-7zM14 3.5h6.5v5H14zM14 12h6.5v8.5H14zM3.5 16h7v4.5h-7z", keywords: "home status stop activity" },
  ] },
  { id: "intelligence", label: "Intelligence", sections: [
    { id: "chat", label: "Chat", icon: "M3 4h14v10H8l-5 4zM10 17h6l5 4V8", keywords: "ask talk voice live call assistant" },
    { id: "jarvis-live", label: `${BRAND.live} (preview)`, icon: "M3 10v4m4-8v12m5-15v18m5-15v12m4-8v4", keywords: "jarvis live voice call talk conversation livekit" },
    { id: "ai-hub", label: "AI Hub", icon: "M7 7h10v10H7zM9 3v4m6-4v4M9 17v4m6-4v4M3 9h4m-4 6h4m10-6h4m-4 6h4", keywords: "models brains download local ollama hardware gpu recommend free qwen gemma colibri cloud unload" },
    { id: "memory", label: "Memory", icon: "M6 4h12v16l-6-4-6 4z", keywords: "notes remember preferences search" },
  ] },
  { id: "connect", label: "Connect", sections: [
    { id: "devices", label: "My devices", icon: "M12 16H3V5h15v3M8 16v3m-4 0h8m3-8h6v10h-6z", keywords: "phone pair privacy mode network tablet" },
    { id: "files", label: "Files", icon: "M3 6h7l2 2h9v11H3z", keywords: "share transfer upload download" },
    { id: "phone", label: "Phone screen", icon: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm3 15h2", keywords: "mirror control" },
    { id: "companion", label: "Companion", icon: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 5a4 4 0 1 0 0 8 4 4 0 0 0 0-8z", keywords: "assistant orb overlay floating briefing monitoring phone personal" },
    { id: "notifications", label: "Notifications", icon: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20h4", keywords: "clipboard calls reply sms" },
  ] },
  { id: "productivity", label: "Productivity", sections: [
    { id: "tasks", label: "Tasks", icon: "M21 12a9 9 0 1 1-9-9m-4 9 3 3 9-10", keywords: "reminders jobs schedule" },
    { id: "developer", label: "Developer", icon: "M3 5h18v14H3zm4 4 3 3-3 3m6 0h4", keywords: "claude code codex agents processes" },
  ] },
  { id: "system", label: "System", sections: [
    { id: "security", label: "Security", icon: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", keywords: "permissions audit lock" },
    { id: "settings", label: "Settings", icon: "M4 7h8m4 0h4M4 17h3m4 0h9M16 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0zm-5 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z", keywords: "appearance theme mode brain voice" },
    { id: "help", label: "Help", icon: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-5v.5M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7", keywords: "help iris support faq troubleshoot guide how question fix" },
  ] },
];

export const SECTIONS = GROUPS.flatMap((group) => group.sections);

export function openSearch() {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }));
}

function readList(key: string): string[] {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) ?? "[]");
    return Array.isArray(value) ? value.filter((item) => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function writeList(key: string, value: string[]) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // The choice lasts until the window closes.
  }
}

export function Icon({ path }: { path: string }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

function NavItem({ item, active, pinned, onOpen, onPin }: {
  item: SectionInfo; active: boolean; pinned: boolean; onOpen: () => void; onPin: () => void;
}) {
  return (
    <div className={active ? "nav-row active" : "nav-row"}>
      <button className={active ? "nav active" : "nav"} aria-current={active ? "page" : undefined}
              title={item.label} onClick={onOpen} data-tour={`nav-${item.id}`}>
        <Icon path={item.icon} />
        <span>{item.label}</span>
      </button>
      <button
        className={pinned ? "pin on" : "pin"}
        aria-label={pinned ? `Unpin ${item.label}` : `Pin ${item.label} to favourites`}
        aria-pressed={pinned}
        title={pinned ? "Unpin" : "Pin to favourites"}
        onClick={onPin}
      >
        <Icon path="m12 3 2.8 5.7 6.3.9-4.6 4.5 1.1 6.3-5.6-3-5.6 3 1.1-6.3-4.6-4.5 6.3-.9z" />
      </button>
    </div>
  );
}

export function Sidebar({ section, onOpen, children }: {
  section: Section; onOpen: (section: Section) => void; children?: React.ReactNode;
}) {
  const [collapsed, setCollapsed] = useState<string[]>(() => readList("jarvis.navCollapsed"));
  const [favourites, setFavourites] = useState<string[]>(() => readList("jarvis.favourites"));

  function toggleGroup(id: string) {
    const next = collapsed.includes(id) ? collapsed.filter((item) => item !== id) : [...collapsed, id];
    setCollapsed(next);
    writeList("jarvis.navCollapsed", next);
  }

  function togglePin(id: string) {
    const next = favourites.includes(id) ? favourites.filter((item) => item !== id) : [...favourites, id];
    setFavourites(next);
    writeList("jarvis.favourites", next);
  }

  const pinned = SECTIONS.filter((item) => favourites.includes(item.id));
  return (
    <>
      {pinned.length > 0 && (
        <div className="nav-group" role="group" aria-label="Favourites">
          <div className="nav-heading static">Favourites</div>
          {pinned.map((item) => (
            <NavItem key={`fav-${item.id}`} item={item} active={false} pinned onOpen={() => onOpen(item.id)}
                     onPin={() => togglePin(item.id)} />
          ))}
        </div>
      )}
      {GROUPS.map((group) => {
        const closed = collapsed.includes(group.id) && !group.sections.some((item) => item.id === section);
        return (
          <div key={group.id} className="nav-group" role="group" aria-label={group.label}>
            <button className="nav-heading" aria-expanded={!closed} onClick={() => toggleGroup(group.id)}>
              {group.label}
              <Icon path={closed ? "m9 6 6 6-6 6" : "m6 9 6 6 6-6"} />
            </button>
            {!closed && group.sections.map((item) => (
              <NavItem key={item.id} item={item} active={item.id === section} pinned={favourites.includes(item.id)}
                       onOpen={() => onOpen(item.id)} onPin={() => togglePin(item.id)} />
            ))}
          </div>
        );
      })}
      {children}
    </>
  );
}

interface Command {
  id: string;
  label: string;
  hint: string;
  run: () => void;
  words: string;
}

export function CommandPalette({ onOpen }: { onOpen: (section: Section) => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (open) {
      setQuery("");
      setIndex(0);
      if (typeof element.showModal === "function" && !element.open) element.showModal();
      else element.setAttribute("open", "");
    } else if (element.open) {
      element.close?.();
      element.removeAttribute("open");
    }
  }, [open]);

  const commands: Command[] = useMemo(() => [
    ...SECTIONS.map((item) => ({ id: item.id, label: item.label, hint: "Go to", words: `${item.label} ${item.keywords}`,
                                 run: () => onOpen(item.id) })),
    ...THEMES.map((theme) => ({ id: `theme-${theme.id}`, label: `Theme: ${theme.label}`, hint: "Appearance",
                                words: `theme appearance ${theme.label} dark light`, run: () => setTheme(theme.id) })),
  ], [onOpen]);

  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = commands.filter((command) => words.every((word) => command.words.toLowerCase().includes(word)));

  function choose(command: Command | undefined) {
    if (!command) return;
    setOpen(false);
    command.run();
  }

  return (
    <dialog ref={dialog} className="palette" aria-label={`Search ${BRAND.assistant}`} onCancel={(event) => { event.preventDefault(); setOpen(false); }}
            onClick={(event) => { if (event.target === dialog.current) setOpen(false); }}>
      {open && (
        <div className="palette-body">
          <input
            autoFocus
            className="palette-input"
            placeholder="Go to a section or search… (Esc closes)"
            aria-label="Search sections and actions"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setIndex(0); }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") { event.preventDefault(); setIndex((value) => Math.min(value + 1, found.length - 1)); }
              if (event.key === "ArrowUp") { event.preventDefault(); setIndex((value) => Math.max(value - 1, 0)); }
              if (event.key === "Enter") { event.preventDefault(); choose(found[index]); }
            }}
          />
          <ul className="palette-list" role="listbox" aria-label="Results">
            {found.map((command, position) => (
              <li key={command.id} role="option" aria-selected={position === index}
                  className={position === index ? "palette-item selected" : "palette-item"}
                  onMouseEnter={() => setIndex(position)} onClick={() => choose(command)}>
                <span>{command.label}</span>
                <span className="muted small">{command.hint}</span>
              </li>
            ))}
            {found.length === 0 && <li className="muted small palette-empty">Nothing matches.</li>}
          </ul>
        </div>
      )}
    </dialog>
  );
}
