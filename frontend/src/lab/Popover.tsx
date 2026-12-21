// A button that opens a small panel beside it (the legend, the help). Not a dialog: it takes no focus, closes on
// Escape or a press outside, and Escape closes it before the screen's own Escape (deselect) sees the key.
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { cx } from "../ui";

interface Props {
  /** what the button says to a screen reader and on hover; the visible content is `button` */
  label: string;
  button: ReactNode;
  /** where the panel opens from the button: below it (a toolbar) or above it (a bar at the bottom) */
  side: "below" | "above";
  className?: string;
  children: ReactNode;
}

export function Popover({ label, button, side, className, children }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      setOpen(false);
      root.current?.querySelector("button")?.focus();
    };
    const onPress = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("pointerdown", onPress, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("pointerdown", onPress, true);
    };
  }, [open]);

  return (
    <div className="pop" ref={root}>
      <button type="button" className={cx("btn btn-sm", className ?? "btn-secondary", open && "is-on")} aria-expanded={open} aria-controls={open ? id : undefined} aria-label={label} title={label} onClick={() => setOpen((o) => !o)}>
        {button}
      </button>
      {open ? (
        <div id={id} className={cx("pop-panel", `pop-${side}`)} role="group" aria-label={label}>
          {children}
        </div>
      ) : null}
    </div>
  );
}
