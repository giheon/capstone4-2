// The style files as files (design 46, stage 2). Every sheet is global and loads on every page, so a class written
// bare in two of them is one sheet styling the other's screen by accident: that is how the lab's `.stage` came to
// draw a line across the service's case page. These checks read the files; no browser is opened for them.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/styles");
const SHEETS = ["base.css", "service.css", "service/review.css", "service/audit.css", "service/answers.css", "service/home.css", "service/progress.css", "service/result.css", "lab.css"];

interface Rule {
  selectors: string[];
  /** true when the rule sits inside an at-rule (a media query) */
  nested: boolean;
  line: number;
}

/** the style rules of a sheet: selector lists with their line, comments and keyframes left out */
function rulesOf(sheet: string): Rule[] {
  const text = fs.readFileSync(path.join(dir, sheet), "utf8").replace(/\/\*[\s\S]*?\*\//g, (comment) => comment.replace(/[^\n]/g, ""));
  const rules: Rule[] = [];
  const open: { at: string | null }[] = [];
  let head = "";
  let line = 1;
  let start = 1;
  for (const ch of text) {
    if (ch === "\n") line += 1;
    if (ch === "{") {
      const selector = head.trim();
      head = "";
      if (selector.startsWith("@")) open.push({ at: selector });
      else {
        const ats = open.filter((level) => level.at).map((level) => level.at!);
        if (!ats.some((at) => at.startsWith("@keyframes"))) rules.push({ selectors: selector.split(",").map((part) => part.replace(/\s+/g, " ").trim()), nested: ats.length > 0, line: start });
        open.push({ at: null });
      }
    } else if (ch === "}") {
      open.pop();
      head = "";
    } else if (ch === ";") {
      head = "";
    } else {
      if (!head.trim() && !/\s/.test(ch)) start = line;
      head += ch;
    }
  }
  return rules;
}

/** `.name` or `.name:hover`: a class that stands alone, so it matches wherever the class is used */
const BARE = /^\.([A-Za-z0-9_-]+)(::?[A-Za-z-]+(\([^)]*\))?)*$/;

test("a class written bare is written in one style file only", () => {
  const where = new Map<string, Map<string, number[]>>();
  for (const sheet of SHEETS) {
    for (const rule of rulesOf(sheet)) {
      for (const selector of rule.selectors) {
        const name = BARE.exec(selector)?.[1];
        if (!name) continue;
        const sheets = where.get(name) ?? new Map<string, number[]>();
        sheets.set(sheet, [...(sheets.get(sheet) ?? []), rule.line]);
        where.set(name, sheets);
      }
    }
  }
  const shared = [...where].filter(([, sheets]) => sheets.size > 1).map(([name, sheets]) => `.${name}: ${[...sheets].map(([sheet, lines]) => `${sheet}:${lines.join(",")}`).join(" and ")}`);
  expect(shared, "scope one of them under its theme (`:where(.theme-lab) .name` keeps the weight of the rule), or move the rule to the sheet that owns the class").toEqual([]);
});

test("a class one area's sheet writes bare is not a name the other area's sheet uses", () => {
  // The service's sheets and the lab's are all loaded everywhere. A class bare in one area and named in the other
  // (even scoped there) means the second one's elements take the first one's rule: a part both use belongs in base.css.
  const AREAS: Record<string, string[]> = { service: ["service.css", "service/review.css", "service/audit.css", "service/answers.css", "service/home.css", "service/progress.css", "service/result.css"], lab: ["lab.css"] };
  const bare = new Map<string, Set<string>>();
  const named = new Map<string, Set<string>>();
  for (const [area, sheets] of Object.entries(AREAS)) {
    bare.set(area, new Set());
    named.set(area, new Set());
    for (const sheet of sheets) {
      for (const rule of rulesOf(sheet)) {
        for (const selector of rule.selectors) {
          const name = BARE.exec(selector)?.[1];
          if (name) bare.get(area)!.add(name);
          for (const match of selector.matchAll(/\.([A-Za-z_][A-Za-z0-9_-]*)/g)) named.get(area)!.add(match[1]);
        }
      }
    }
  }
  const crossing: string[] = [];
  for (const [from, to] of [["service", "lab"], ["lab", "service"]]) for (const name of bare.get(from)!) if (named.get(to)!.has(name)) crossing.push(`.${name}: bare in the ${from} sheets, used in the ${to} sheets`);
  expect(crossing, "move the bare rule to base.css, or scope it with :where(.theme-…)").toEqual([]);
});

test("a rule for one class alone is written once in a file", () => {
  const twice: string[] = [];
  for (const sheet of SHEETS) {
    const lines = new Map<string, number[]>();
    for (const rule of rulesOf(sheet)) {
      if (rule.nested || rule.selectors.length !== 1 || !/^\.[A-Za-z0-9_-]+$/.test(rule.selectors[0])) continue;
      lines.set(rule.selectors[0], [...(lines.get(rule.selectors[0]) ?? []), rule.line]);
    }
    for (const [selector, at] of lines) if (at.length > 1) twice.push(`${sheet} ${selector}: lines ${at.join(", ")}`);
  }
  expect(twice, "two rules far apart for the same class read as two different things: write it once").toEqual([]);
});
