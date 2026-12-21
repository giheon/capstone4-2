// What every comparison in the Lab shares (design 46, stage 6): a difference from the base, the "differences only"
// switch, and an id that breaks only where it is joined.
import { Fragment } from "react";
import { ArrowDownRight, ArrowUpRight } from "lucide-react";
import { cx } from "../ui";

/** which side of a value is better; a value with no better side has none */
export type Better = "higher" | "lower";

/**
 * A difference from the base, said three times: the sign and a mark point the way the value went, a word says
 * whether that is better or worse, and the word's colour says it again (green better, amber worse: red stays for
 * what failed). A value with no better side says only which way it went, in no colour. `text` is the size of the
 * difference, already written in the value's own unit.
 */
export function Change({ diff, better, text, className }: { diff: number; better: Better | null | undefined; text: string; className?: string }) {
  if (diff === 0) return <span className={cx("delta", className)}>같음</span>;
  const up = diff > 0;
  const good = better ? up === (better === "higher") : null;
  const Icon = up ? ArrowUpRight : ArrowDownRight;
  return (
    <span className={cx("delta", good === true && "is-good", good === false && "is-bad", className)}>
      <Icon size={12} aria-hidden="true" />
      {up ? "+" : "−"}
      {text}
      <span className="delta-word"> {good === null ? (up ? "늘어남" : "줄어듦") : good ? "좋아짐" : "나빠짐"}</span>
    </span>
  );
}

/** the one switch that hides what is the same, with how many of each there are */
export function OnlyDifferences({ on, onChange, changed, total }: { on: boolean; onChange: (on: boolean) => void; changed: number; total: number }) {
  return (
    <div className="only-diff">
      <label className="check small">
        <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} />
        차이 나는 항목만
      </label>
      <span className="only-diff-note">
        차이 {changed} · 같음 {total - changed}
      </span>
    </div>
  );
}

/** An id (a profile, a node, a file) that breaks only where it is joined: after a hyphen, an underscore, a slash or a dot */
export function LabId({ id, className }: { id: string; className?: string }) {
  const parts = id.split(/(?<=[-_/.])/);
  return (
    <span className={cx("lab-id", className)}>
      {parts.map((part, i) => (
        <Fragment key={i}>
          {i ? <wbr /> : null}
          {part}
        </Fragment>
      ))}
    </span>
  );
}
