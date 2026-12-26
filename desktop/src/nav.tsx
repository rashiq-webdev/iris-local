import { useEffect, useMemo, useRef, useState } from "react";
import { setTheme, THEMES } from "./theme";
import { BRAND } from "./branding";
import SlideMark from "./ui/SlideMark";

export type Section =
  | "overview" | "chat" | "jarvis-live" | "ai-hub" | "ai-workspace" | "models" | "memory" | "devices" | "files" | "phone" | "notifications" | "companion" | "tasks" | "developer"
  | "security" | "settings" | "help";

export type Parent = "home" | "ask" | "ai-hub" | "devices" | "activity" | "settings" | "help";

/** The six top-level items (Help is docked at the bottom). `open` is the section the item opens; `tour` is its tour anchor. */
export interface ParentInfo { id: Parent; label: string; icon: string; open: Section; tour?: string; keywords: string }

export const PARENTS: ParentInfo[] = [
  { id: "home", label: "Home", open: "overview", tour: "nav-overview", keywords: "start status stop",
    icon: "M3 11 12 3l9 8M5 9.5V20h5v-6h4v6h5V9.5" },
  { id: "ask", label: "Ask Iris", open: "chat", tour: "nav-chat", keywords: "chat talk ask assistant",
    icon: "M4 4h16v12H9l-5 4z" },
  { id: "ai-hub", label: "AI Hub", open: "ai-hub", keywords: "hub",
    icon: "M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM12 9.5V4m0 16v-5.5M4.5 8l5.2 3M14.3 13l5.2 3M4.5 16l5.2-3M14.3 11l5.2-3" },
  { id: "devices", label: "Devices", open: "devices", tour: "nav-devices", keywords: "phone tablet",
    icon: "M12 16H3V5h15v3M8 16v3m-4 0h8m3-8h6v10h-6z" },
  { id: "activity", label: "Activity", open: "tasks", keywords: "history reminders jobs",
    icon: "M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5m4-1v5l3 2" },
  { id: "settings", label: "Settings", open: "settings", keywords: "preferences",
    icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" },
  { id: "help", label: "Help", open: "help", tour: "nav-help", keywords: "support faq troubleshoot guide",
    icon: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-5v.5M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.4-1 .9-1 1.7" },
];
/** The six items of the main list, in order; Help is docked below them. */
export const MAIN_PARENTS = PARENTS.filter((item) => item.id !== "help");
export const HELP_PARENT = PARENTS.find((item) => item.id === "help")!;

export interface SectionInfo {
  id: Section;
  label: string;   // the sub-navigation label (and the Ctrl+K entry)
  title?: string;  // what Help calls the screen, when the label alone would not say it
  parent: Parent;
  keywords: string;
}

// Every existing section keeps its id and its routing; each now lives under one of the six items.
export const SECTIONS: SectionInfo[] = [
  { id: "overview", label: "Overview", title: "Home", parent: "home", keywords: "home status stop activity" },
  { id: "jarvis-live", label: `${BRAND.live} (preview)`, parent: "home", keywords: "jarvis live voice call talk conversation livekit" },
  { id: "chat", label: "Ask Iris", title: "Ask Iris", parent: "ask", keywords: "chat ask talk voice live call assistant" },
  { id: "ai-hub", label: "Models and brains", title: "AI Hub", parent: "ai-hub", keywords: "ai hub models brains download local ollama hardware gpu recommend free qwen gemma colibri cloud unload community" },
  { id: "ai-workspace", label: "AI workspace", title: "AI workspace", parent: "ai-hub", keywords: "agent autonomous plan task steps approve pause stop retry brain budget progress" },
  { id: "memory", label: "Memory", parent: "ai-hub", keywords: "notes remember preferences search" },
  { id: "devices", label: "My devices", parent: "devices", keywords: "phone pair privacy mode network tablet" },
  { id: "files", label: "Files", parent: "devices", keywords: "share transfer upload download" },
  { id: "phone", label: "Phone screen", parent: "devices", keywords: "mirror control" },
  { id: "notifications", label: "Notifications", parent: "devices", keywords: "clipboard calls reply sms" },
  { id: "tasks", label: "Tasks", parent: "activity", keywords: "reminders jobs schedule history" },
  { id: "developer", label: "Developer", parent: "activity", keywords: "claude code codex agents processes" },
  { id: "settings", label: "General", title: "Settings", parent: "settings", keywords: "settings appearance theme mode brain voice about" },
  { id: "security", label: "Security", parent: "settings", keywords: "permissions audit lock privacy" },
  { id: "companion", label: "Companion", parent: "settings", keywords: "assistant orb overlay floating briefing monitoring phone personal" },
  { id: "help", label: "Help", parent: "help", keywords: "help iris support faq troubleshoot guide how question fix" },
];

/** The item a section lives under. "models" is the old Models page, now the AI Hub's Brains tab. */
export function parentOf(section: Section): Parent {
  if (section === "models") return "ai-hub";
  return SECTIONS.find((item) => item.id === section)?.parent ?? "home";
}

/** The sections shown in the sub-navigation of a parent page (none when the parent has just one view). */
export function subSections(parent: Parent): SectionInfo[] {
  const list = SECTIONS.filter((item) => item.parent === parent);
  return list.length > 1 ? list : [];
}

export function openSearch() {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }));
}

export function Icon({ path }: { path: string }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={path} />
    </svg>
  );
}

function NavItem({ item, active, onOpen }: { item: ParentInfo; active: boolean; onOpen: () => void }) {
  return (
    <button className={active ? "nav active" : "nav"} aria-current={active ? "page" : undefined}
            title={item.label} onClick={onOpen} data-tour={item.tour}>
      <Icon path={item.icon} />
      <span>{item.label}</span>
    </button>
  );
}

/** The Iris eye glyph of the Aurora design (title bar 20 px, left rail 32 px). */
export function EyeGlyph({ size = 20 }: { size?: number }) {
  return (
    <svg className="eye-glyph" width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false">
      <path d="M3.5 16C6.4 10.6 10.9 8 16 8C21.1 8 25.6 10.6 28.5 16C25.6 21.4 21.1 24 16 24C10.9 24 6.4 21.4 3.5 16Z"
            stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" fill="var(--panel)" />
      <circle cx="16" cy="16" r="5.25" fill="var(--accent)" />
      <circle cx="16" cy="16" r="2.25" fill="var(--bg)" />
    </svg>
  );
}

/** The left rail: brand, the six items, any waiting-approval notices (children), then the one docked Help item. */
export function Sidebar({ section, onOpen, children }: {
  section: Section; onOpen: (section: Section) => void; children?: React.ReactNode;
}) {
  const current = parentOf(section);
  const open = (item: ParentInfo) => () => { if (current !== item.id) onOpen(item.open); };
  return (
    <>
      <div className="sidebar-main">
        <div className="brand">
          <EyeGlyph size={32} />
          <div className="brand-text">
            <span className="brand-name">{BRAND.product}</span>
            <span className="brand-tagline">Private AI on your computer</span>
          </div>
        </div>
        <nav aria-label="App navigation" className="nav-list">
          <SlideMark active={current} />
          {MAIN_PARENTS.map((item) => (
            <NavItem key={item.id} item={item} active={item.id === current} onOpen={open(item)} />
          ))}
        </nav>
        {children}
      </div>
      <div className="sidebar-foot">
        <NavItem item={HELP_PARENT} active={current === "help"} onOpen={open(HELP_PARENT)} />
      </div>
    </>
  );
}

/** Title bar: the eye, "IRIS Local · <PC>", the centred command-search pill, and the connection state. */
export function TitleBar({ pcName, connected, onHelp }: { pcName?: string; connected: boolean; onHelp: () => void }) {
  return (
    <header className="app-bar">
      <div className="app-title">
        <EyeGlyph size={20} />
        <span className="app-title-name">{BRAND.product}</span>
        <span className="app-title-pc">· {pcName || "Windows PC"}</span>
      </div>
      <button type="button" className="search-pill" aria-label="Search Ctrl K" title={`Search ${BRAND.assistant} (Ctrl+K)`} onClick={openSearch}>
        <Icon path="M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0zm-2 4 6 6" />
        <span className="search-pill-text">Search commands, models, or devices</span>
        <kbd>Ctrl+K</kbd>
      </button>
      <div className="app-bar-end">
        <div className={connected ? "app-connection connected" : "app-connection"} role="status">
          <span className="app-status-dot" aria-hidden="true" />
          {connected ? `Connected to ${BRAND.assistant}` : "Reconnecting…"}
        </div>
        <button type="button" className="small-button help-ask" aria-label="Ask Iris for help (Ctrl+/)" title="Ask Iris for help (Ctrl+/)" onClick={onHelp}>Help me</button>
      </div>
    </header>
  );
}

/** Iris is paused (Emergency stop, the tray or the hotkey): say so on every screen and offer the way back. Without it the only
 *  way to resume was the tray icon's menu. */
export function PausedBanner({ onResume }: { onResume: () => Promise<unknown> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function resume() {
    setBusy(true);
    setError("");
    try {
      await onResume();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="offline-banner paused-banner" role="status">
      <span>
        <strong>{BRAND.assistant} is paused.</strong> It will not answer or do anything until you resume it.
        {error && <span className="paused-banner-error" role="alert"> Could not resume: {error}</span>}
      </span>
      <button type="button" className="primary small-button" disabled={busy} onClick={() => void resume()}>
        {busy ? "Resuming…" : `Resume ${BRAND.assistant}`}
      </button>
    </div>
  );
}

/** Sub-views of the open item (e.g. Devices: My devices, Files, Phone screen, Notifications). Shown only when there are several. */
export function SubNav({ section, onOpen }: { section: Section; onOpen: (section: Section) => void }) {
  const parent = parentOf(section);
  const list = subSections(parent);
  if (list.length === 0) return null;
  const here: Section = section === "models" ? "ai-hub" : section;  // "models" is the Hub under its old id
  return (
    <nav key={parent} className="tabs subnav" aria-label={`${PARENTS.find((item) => item.id === parent)?.label ?? ""} sections`}>
      <SlideMark active={here} />
      {list.map((item) => (
        <button key={item.id} type="button" className="tab" aria-current={item.id === here ? "page" : undefined}
                onClick={() => { if (item.id !== here) onOpen(item.id); }}>
          {item.label}
        </button>
      ))}
    </nav>
  );
}

// Inner tabs a person may look for by name (ids the views really have).
const INNER: { section: Section; tab: string; label: string; hint: string; words: string }[] = [
  { section: "settings", tab: "general", label: "Appearance", hint: "Settings", words: "theme dark light amoled motion" },
  { section: "settings", tab: "about", label: "About", hint: "Settings", words: "version setup update" },
  { section: "ai-hub", tab: "brains", label: "Brains", hint: "AI Hub", words: "brain profiles fast everyday advanced" },
  { section: "ai-hub", tab: "community", label: "Community models", hint: "AI Hub", words: "community security lab import" },
];

interface Command {
  id: string;
  label: string;
  hint: string;
  run: () => void;
  words: string;
}

export function CommandPalette({ onOpen }: { onOpen: (section: Section, tab?: string) => void }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const results = useRef<HTMLUListElement>(null);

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

  // The arrow keys can pass the end of what fits: keep the chosen line in sight.
  useEffect(() => { results.current?.querySelector(".selected")?.scrollIntoView?.({ block: "nearest" }); }, [index]);

  const commands: Command[] = useMemo(() => [
    ...SECTIONS.map((item) => {
      const parent = PARENTS.find((entry) => entry.id === item.parent)!;
      return { id: item.id, label: item.label, hint: `Go to · ${parent.label}`,
               words: `${item.label} ${parent.label} ${parent.keywords} ${item.keywords}`, run: () => onOpen(item.id) };
    }),
    ...INNER.map((item) => ({ id: `${item.section}-${item.tab}`, label: item.label, hint: `Go to · ${item.hint}`,
                              words: `${item.label} ${item.hint} ${item.words}`, run: () => onOpen(item.section, item.tab) })),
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
            aria-controls="palette-results"
            aria-activedescendant={found[index] ? `palette-${found[index].id}` : undefined}
            value={query}
            onChange={(event) => { setQuery(event.target.value); setIndex(0); }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") { event.preventDefault(); setIndex((value) => Math.min(value + 1, found.length - 1)); }
              if (event.key === "ArrowUp") { event.preventDefault(); setIndex((value) => Math.max(value - 1, 0)); }
              if (event.key === "Enter") { event.preventDefault(); choose(found[index]); }
            }}
          />
          <ul ref={results} id="palette-results" className="palette-list" role="listbox" aria-label="Results">
            {found.map((command, position) => (
              <li key={command.id} id={`palette-${command.id}`} role="option" aria-selected={position === index}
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
