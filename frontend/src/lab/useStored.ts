// A view preference kept in localStorage (the summary collapsed, the task flow folded). Storage may be missing or refuse
// (private mode, blocked site data): the screen then works with the value it was given and forgets it on reload.
import { useCallback, useState } from "react";

function read<T>(key: string, fallback: T, valid: (value: unknown) => value is T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    const value: unknown = JSON.parse(raw);
    return valid(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

export function useStored<T>(key: string, fallback: T | (() => T), valid: (value: unknown) => value is T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => read(key, typeof fallback === "function" ? (fallback as () => T)() : fallback, valid));
  const store = useCallback(
    (next: T) => {
      setValue(next);
      try {
        window.localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // kept for this visit only
      }
    },
    [key],
  );
  return [value, store];
}

export const isBoolean = (value: unknown): value is boolean => typeof value === "boolean";
