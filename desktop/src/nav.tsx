import { useEffect, useMemo, useRef, useState } from "react";
import { setTheme, THEMES } from "./theme";

/**
 * The app's sections, grouped as in docs/product/DESIGN_SYSTEM.md (Home / Intelligence / Connect / Productivity /
 * System), with collapsible groups, favourites pinned on top, and Ctrl+K search. Only sections with a real backend are
 * listed (Skills and MCP servers come when their APIs exist).
 */
export type Section =
  | "overview" | "chat" | "jarvis-live" | "models" | "memory" | "devices" | "files" | "phone" | "notifications" | "tasks" | "developer"
  | "security" | "settings";

export interface SectionInfo {
  id: Section;
  label: string;
  icon: string;          // an SVG path (24×24, stroked)
  keywords: string;      // extra words Ctrl+K search matches
}

export const GROUPS: { id: string; label: string; sections: SectionInfo[] }[] = [
  { id: "home", label: "Home", sections: [
    { id: "overview", label: "Overview", icon: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z", keywords: "home status stop activity" },
  ] },
  { id: "intelligence", label: "Intelligence", sections: [
    { id: "chat", label: "Chat", icon: "M4 5h16v11H8l-4 4z", keywords: "ask talk voice live call assistant" },
    { id: "jarvis-live", label: "Jarvis Live (preview)", icon: "M12 3a9 9 0 100 18 9 9 0 000-18zM8 12h1M11 9v6M14 10v4M16 12h0", keywords: "jarvis live voice call talk conversation livekit" },
    { id: "models", label: "Models", icon: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5", keywords: "brain ollama cloud claude colibri gpu" },
    { id: "memory", label: "Memory", icon: "M6 4h12v16l-6-4-6 4z", keywords: "notes remember preferences search" },
  ] },
  { id: "connect", label: "Connect", sections: [
    { id: "devices", label: "My devices", icon: "M7 3h10v18H7zM11 18h2", keywords: "phone pair privacy mode network tablet" },
    { id: "files", label: "Files", icon: "M3 6h7l2 2h9v11H3z", keywords: "share transfer upload download" },
    { id: "phone", label: "Phone screen", icon: "M8 3h8v18H8zM4 8v8M20 8v8", keywords: "mirror control" },
    { id: "notifications", label: "Notifications", icon: "M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 20h4", keywords: "clipboard calls reply sms" },
  ] },
  { id: "productivity", label: "Productivity", sections: [
    { id: "tasks", label: "Tasks", icon: "M5 6h14M5 12h14M5 18h9", keywords: "reminders jobs schedule" },
    { id: "developer", label: "Developer", icon: "M8 8l-4 4 4 4M16 8l4 4-4 4M13 6l-2 12", keywords: "claude code codex agents processes" },
  ] },
  { id: "system", label: "System", sections: [
    { id: "security", label: "Security", icon: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z", keywords: "permissions audit lock" },
    { id: "settings", label: "Settings", icon: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM4 12h2M18 12h2M12 4v2M12 18v2", keywords: "appearance theme mode brain voice" },
  ] },
];

export const SECTIONS = GROUPS.flatMap((group) => group.sections);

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
    // storage blocked: the choice lasts until the window closes
  }
}

export function Icon({ path }: { path: string }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

function NavItem({ item, active, pinned, onOpen, onPin }: {
  item: SectionInfo; active: boolean; pinned: boolean; onOpen: () => void; onPin: () => void;
}) {
  return (
    <div className={active ? "nav-row active" : "nav-row"}>
      <button className={active ? "nav active" : "nav"} aria-current={active ? "page" : undefined} onClick={onOpen}>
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
        ★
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
              <span className="chevron" aria-hidden="true">{closed ? "▸" : "▾"}</span>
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

/** Ctrl+K: jump to any section or run a few safe actions (theme). Consequential actions stay on their screens. */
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
    <dialog ref={dialog} className="palette" aria-label="Search Jarvis" onCancel={(event) => { event.preventDefault(); setOpen(false); }}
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
