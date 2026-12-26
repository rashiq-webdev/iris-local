import { useId, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import SlideMark from "./SlideMark";

interface Tab { id: string; label: string }

/** A request from Help to show one tab of a view (the id must be one the view really has). */
export interface TabRequest { tab: string; nonce: number }

interface TabsProps {
  tabs: Tab[];
  active: string;
  onChange: (id: string) => void;
  children: ReactNode;
  label?: string;
}

export function useRememberedTab(page: string, tabs: Tab[]) {
  const key = `jarvis.tab.${page}`;
  const [remembered, setRemembered] = useState<string | undefined>(() => {
    try {
      const saved = window.localStorage.getItem(key);
      return tabs.find((tab) => tab.id === saved)?.id;
    } catch {
      return undefined;
    }
  });

  function select(id: string) {
    setRemembered(id);
    try {
      window.localStorage.setItem(key, id);
    } catch {
      // The selection still works for this page visit.
    }
  }

  return [remembered, select] as const;
}

export default function Tabs({ tabs, active, onChange, children, label }: TabsProps) {
  const prefix = useId();
  const tabId = (id: string) => `${prefix}-tab-${id}`;
  const panelId = (id: string) => `${prefix}-panel-${id}`;

  function move(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let nextIndex: number;
    switch (event.key) {
      case "ArrowLeft": nextIndex = (index + tabs.length - 1) % tabs.length; break;
      case "ArrowRight": nextIndex = (index + 1) % tabs.length; break;
      case "Home": nextIndex = 0; break;
      case "End": nextIndex = tabs.length - 1; break;
      default: return;
    }
    event.preventDefault();
    const next = tabs[nextIndex].id;
    onChange(next);
    event.currentTarget.ownerDocument.getElementById(tabId(next))?.focus();
  }

  return (
    <>
      <div className="tabs" role="tablist" aria-label={label}>
        <SlideMark active={active} />
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            id={tabId(tab.id)}
            className="tab"
            type="button"
            role="tab"
            aria-selected={tab.id === active}
            aria-controls={panelId(tab.id)}
            tabIndex={tab.id === active ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(event) => move(event, index)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="tab-panel" id={panelId(active)} role="tabpanel" aria-labelledby={tabId(active)} tabIndex={0}>
        {children}
      </div>
      {tabs.filter((tab) => tab.id !== active).map((tab) => (
        <div key={tab.id} id={panelId(tab.id)} role="tabpanel" aria-labelledby={tabId(tab.id)} hidden />
      ))}
    </>
  );
}
