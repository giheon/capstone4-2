// The contents of the result: every section of the report by its name, with the reader's place marked. On a wide
// window it is a rail that stays beside the column; on a narrow one a bar under the work bar that opens the list.
import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { cx } from "../../ui";
import type { SectionLink } from "./model";

/** how far under the frame's bars the reading line is: a section is "being read" once its top has passed it */
const LINE = 28;

/**
 * Where the bars over the text end, in px from the top of the window: the frame's, and on a narrow window the
 * contents bar once it is held under them (before that it is a part of the page like any other).
 */
function barsBottom(): number {
  const frame = document.querySelector(".workbar") ?? document.querySelector(".app-header");
  const bottom = frame ? frame.getBoundingClientRect().bottom : 0;
  const bar = document.querySelector<HTMLElement>(".rtoc-bar");
  if (!bar || !bar.getClientRects().length) return bottom;
  const held = bar.getBoundingClientRect();
  return Math.abs(held.top - bottom) <= 2 ? held.bottom : bottom;
}

/**
 * The section being read: the last one whose top has passed the reading line. A section pressed in the contents
 * lands on the line (its scroll margin puts it there), so the rule marks it; but the last sections of a page never
 * reach the line, and the page stops at its end with an earlier section on it. A section pressed is therefore held
 * while the page is at its end with that section in view, and let go as soon as the page is anywhere else. The
 * hold is told by where the page is, not by time, so a reader who scrolls on at once is followed at once.
 */
export function useHere(ids: string[]): [string | null, (id: string) => void] {
  const key = ids.join(" ");
  const [here, setHere] = useState<string | null>(ids[0] ?? null);
  const pin = useRef<string | null>(null);
  useEffect(() => {
    const list = key ? key.split(" ") : [];
    let frame = 0;
    const read = () => {
      frame = 0;
      const pinned = pin.current ? document.getElementById(pin.current) : null;
      if (pinned) {
        const root = document.documentElement;
        const atEnd = window.scrollY + window.innerHeight >= root.scrollHeight - 2;
        if (atEnd && pinned.getBoundingClientRect().top < window.innerHeight) return;
      }
      pin.current = null;
      const line = barsBottom() + LINE;
      let now = list[0] ?? null;
      for (const id of list) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= line) now = id;
      }
      setHere(now);
    };
    const ask = () => {
      if (!frame) frame = requestAnimationFrame(read);
    };
    read();
    window.addEventListener("scroll", ask, { passive: true });
    window.addEventListener("resize", ask);
    return () => {
      if (frame) cancelAnimationFrame(frame);
      window.removeEventListener("scroll", ask);
      window.removeEventListener("resize", ask);
    };
  }, [key]);
  const go = (id: string) => {
    pin.current = id;
    setHere(id);
  };
  return [here, go];
}

export function Toc({ sections, here, onGo }: { sections: SectionLink[]; here: string | null; onGo: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const current = sections.find((s) => s.id === here);
  return (
    <nav className={cx("rtoc", open && "is-open")} aria-label="보고서 목차">
      <h2 className="rtoc-title">보고서 목차</h2>
      {/* the narrow window's bar: the list is behind this button, and the bar says which section is being read */}
      <button type="button" className="rtoc-bar" aria-expanded={open} aria-controls="rtoc-list" onClick={() => setOpen(!open)}>
        <span className="rtoc-bar-word">목차</span>
        <span className="rtoc-bar-here">{current?.label ?? ""}</span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      <ol id="rtoc-list" className="rtoc-list">
        {sections.map((s) => (
          <li key={s.id}>
            <a
              href={`#${s.id}`}
              className="rtoc-link"
              aria-current={s.id === here ? "location" : undefined}
              onClick={() => {
                onGo(s.id);
                setOpen(false);
              }}
            >
              <span className="rtoc-name">{s.label}</span>
              {s.note ? <span className={cx("rtoc-note", `is-${s.note.tone}`)}>{s.note.text}</span> : null}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
