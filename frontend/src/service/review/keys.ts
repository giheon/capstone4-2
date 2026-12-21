// The keys of the plan review (design 46 §5.1). As in any tool for looking at video, the space bar plays and
// pauses, ← → move the clock and ↑ ↓ move through the targets. The keyboard's own meanings are kept by one rule:
//
//   A control that shows its focus keeps its keys. A control that was only clicked keeps the focus, not the keys.
//
// "Shows its focus" is the browser's own test (:focus-visible) at the moment the control got the focus: it was
// reached with the keyboard. So Tab to a button and Space presses it, Tab to the treatment and the arrows change it,
// as everywhere. But click a row and Space plays the picture (the row is not pressed again), and click a treatment
// and → moves the clock (the treatment is not changed by a key meant for the picture). A place where keys are typed
// or pick a value (a text or number field, a select, the slider's and the tab list's arrows) always keeps them.
import { useEffect, useRef } from "react";

/** where keys are typed or choose a value: every key is the field's */
const FIELD =
  "textarea, select, [contenteditable=''], [contenteditable='true'], input:not([type='radio']):not([type='checkbox']):not([type='range']):not([type='button']):not([type='submit']):not([type='reset'])";
/** controls the space bar presses */
const PRESSED = "button, a[href], summary, [role='button'], [role='tab'], input[type='radio'], input[type='checkbox'], input[type='button'], input[type='submit'], input[type='reset']";
/** controls whose arrow keys always pick a value */
const ARROWS = "input[type='range'], [role='tablist']";
/** controls whose arrow keys pick a value once they show their focus */
const ARROWS_SHOWN = "input[type='radio']";

export interface ScreenKeys {
  /** space: play or pause */
  toggle: () => void;
  /** ← →: move the clock by this many seconds */
  seekBy: (seconds: number) => void;
  /** ↑ ↓: the previous or the next target; `focusShown` says the focused control shows its focus (it was reached with the keyboard) */
  step: (by: 1 | -1, focusShown: boolean) => void;
}

export function useScreenKeys(keys: ScreenKeys): void {
  const latest = useRef(keys);
  latest.current = keys;

  useEffect(() => {
    // whether the focused control shows its focus: asked when it gets the focus, and gone with a pointer press
    let shown = document.activeElement instanceof HTMLElement && document.activeElement !== document.body && document.activeElement.matches(":focus-visible");
    const onFocusIn = (e: FocusEvent) => {
      shown = e.target instanceof Element && e.target.matches(":focus-visible");
    };
    const onFocusOut = () => {
      shown = false;
    };
    const onPointerDown = () => {
      shown = false;
    };
    /** the control the key would go to, or null when the key is the screen's */
    const owner = (e: KeyboardEvent): "field" | "control" | null => {
      const el = e.target instanceof Element ? e.target : null;
      if (!el) return null;
      if (el.closest(FIELD)) return "field";
      if (e.key === " ") return shown && el.closest(PRESSED) ? "control" : null;
      if (el.closest(ARROWS) || (shown && el.closest(ARROWS_SHOWN))) return "control";
      return null;
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const arrow = e.key === "ArrowLeft" || e.key === "ArrowRight" || e.key === "ArrowUp" || e.key === "ArrowDown";
      if (e.key !== " " && !arrow) return;
      if (owner(e)) return;
      e.preventDefault();
      if (e.key === " ") {
        if (!e.repeat) latest.current.toggle();
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        latest.current.seekBy((e.shiftKey ? 0.1 : 1) * (e.key === "ArrowLeft" ? -1 : 1));
      } else {
        latest.current.step(e.key === "ArrowUp" ? -1 : 1, shown);
      }
    };
    // a button is pressed when the space bar comes up: for a control that does not keep the key, that press is taken too
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.key === " " && !e.metaKey && !e.ctrlKey && !e.altKey && !owner(e)) e.preventDefault();
    };
    window.addEventListener("focusin", onFocusIn);
    window.addEventListener("focusout", onFocusOut);
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("focusin", onFocusIn);
      window.removeEventListener("focusout", onFocusOut);
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  }, []);
}
