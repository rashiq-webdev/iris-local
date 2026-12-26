import { useLayoutEffect, useRef } from "react";

const CHOSEN = '[aria-selected="true"], [aria-current="page"]';

/** The highlight behind the chosen tab or menu item, which slides to the next one instead of jumping. Put it as the FIRST child of
 *  a list whose chosen item carries aria-selected or aria-current. It only decorates: until it has measured the list (and wherever
 *  nothing can be measured) the list keeps its ordinary highlight, because the styles that hide that one need `data-marked`. */
export default function SlideMark({ active }: { active: string }) {
  const mark = useRef<HTMLSpanElement>(null);
  const placed = useRef(false);

  useLayoutEffect(() => {
    const element = mark.current;
    const list = element?.parentElement;
    if (!element || !list) return;

    function place(slide: boolean) {
      if (!element || !list) return;
      const chosen = list.querySelector<HTMLElement>(CHOSEN);
      if (!chosen || !chosen.offsetWidth) {
        placed.current = false;
        list.removeAttribute("data-marked");
        return;
      }
      element.style.transition = slide && placed.current ? "" : "none";
      element.style.width = `${chosen.offsetWidth}px`;
      element.style.height = `${chosen.offsetHeight}px`;
      element.style.transform = `translate(${chosen.offsetLeft}px, ${chosen.offsetTop}px)`;
      list.setAttribute("data-marked", "");
      placed.current = true;
    }

    place(true);
    if (typeof ResizeObserver === "undefined") return;
    let first = true;   // an observer always reports once at the start; that must not cut the slide short
    const watcher = new ResizeObserver(() => { if (first) first = false; else place(false); });
    watcher.observe(list);
    for (const child of list.children) if (child !== element) watcher.observe(child);
    return () => watcher.disconnect();
  }, [active]);

  return <span ref={mark} className="slide-mark" aria-hidden="true" />;
}
