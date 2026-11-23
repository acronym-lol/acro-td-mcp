// The td_guide reference files against the test TouchDesigner: every operator type they name
// exists, every parameter their Python snippets set on an operator of a known type exists on it,
// and a string set on a menu parameter is one of its items.
// Skipped unless the guard in lib/guard.ts passes. Run: ACRO_TD_LIVE=1 npm run test:live
//
// A parameter is checked only when its operator's type is clear from the snippets: `x.par.name`
// where `x = something.create(someTYPE, ...)` comes earlier in the same block, or where `x` is
// made with one type only across the file. Lines with a `# WRONG` comment show a mistake on
// purpose and aren't checked.
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { liveGuard, MODULE_DIR } from "./lib/guard.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

const REFERENCE = resolve(MODULE_DIR, "reference");
// Its own sandbox: other live tests use /mcp_test
const SANDBOX = "/guide_test";
const FAMILY = "TOP|CHOP|SOP|POP|DAT|COMP|MAT";
const TYPE_NAME = new RegExp(`\\b[a-z][A-Za-z0-9]*(?:${FAMILY})\\b`, "g");
const CREATE = new RegExp(`^\\s*(\\w+)\\s*=\\s*.*?\\.create\\(\\s*([a-z][A-Za-z0-9]*(?:${FAMILY}))\\b`);
const PAR_USE = /\b(\w+)\.par\.([A-Za-z_]\w*)(?:\s*=\s*(['"])([^'"]*)\3)?/g;

interface Doc { file: string; text: string }
/** value: a string literal assigned to the parameter, if any */
interface ParUse { type: string; par: string; value?: string; where: string }

const docs: Doc[] = readdirSync(REFERENCE)
  .filter((f) => f.endsWith(".md"))
  .map((file) => ({ file, text: readFileSync(resolve(REFERENCE, file), "utf-8") }));

/** Every operator type name in the files, with the first place each appears. */
function typeNames(): Map<string, string> {
  const names = new Map<string, string>();
  for (const { file, text } of docs) {
    text.split("\n").forEach((line, i) => {
      for (const m of line.matchAll(TYPE_NAME)) if (!names.has(m[0])) names.set(m[0], `${file}:${i + 1}`);
    });
  }
  return names;
}

/** Python blocks with the line each starts on. */
function pythonBlocks(text: string): { start: number; lines: string[] }[] {
  const blocks: { start: number; lines: string[] }[] = [];
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() !== "```python") continue;
    const start = i + 2;
    const body: string[] = [];
    for (i++; i < lines.length && lines[i].trim() !== "```"; i++) body.push(lines[i]);
    blocks.push({ start, lines: body });
  }
  return blocks;
}

/** Parameter uses whose operator type is unambiguous. */
function parUses(): ParUse[] {
  const uses: ParUse[] = [];
  for (const { file, text } of docs) {
    const blocks = pythonBlocks(text);
    // Variables made with exactly one type across the whole file
    const fileTypes = new Map<string, Set<string>>();
    for (const b of blocks) {
      for (const line of b.lines) {
        const m = line.match(CREATE);
        if (m) fileTypes.set(m[1], (fileTypes.get(m[1]) ?? new Set()).add(m[2]));
      }
    }
    for (const b of blocks) {
      const local = new Map<string, string>();
      b.lines.forEach((line, i) => {
        const made = line.match(CREATE);
        if (made) local.set(made[1], made[2]);
        if (/#\s*WRONG/.test(line)) return;
        for (const m of line.matchAll(PAR_USE)) {
          const across = fileTypes.get(m[1]);
          const type = local.get(m[1]) ?? (across?.size === 1 ? [...across][0] : undefined);
          if (type) uses.push({ type, par: m[2], value: m[4], where: `${file}:${b.start + i}` });
        }
      });
    }
  }
  return uses;
}

// For each type: {par: null} when the parameter is missing (with the closest names),
// {par: [menu names]} when it's a strict menu, and nothing when it's any other kind.
const PAR_CHECK = `
def check(td, difflib, s, want):
    out = {}
    for kind, names in want.items():
        if not isinstance(getattr(td, kind, None), type):
            continue  # the type test reports it
        o = s.op('p_' + kind) or s.create(getattr(td, kind), 'p_' + kind)
        have = {p.name: p for p in o.pars()}
        out[kind] = {}
        for n in names:
            p = have.get(n)
            if p is None:
                out[kind][n] = {'missing': difflib.get_close_matches(n, list(have), 3, 0.5)}
            elif p.style == 'Menu' and len(p.menuNames):
                # A menu filled at run time (devices, sources) is empty here: not checked
                out[kind][n] = {'menu': list(p.menuNames)}
    return out
`;

describe("live: td_guide reference files", { skip }, () => {
  let td: TD;

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    // Destroy and create happen on different frames
    await td.exec(`if op('${SANDBOX}'):\n    op('${SANDBOX}').destroy()`);
    await td.waitFrames(2);
    await td.exec(
      `ys = [c.nodeY for c in root.children]\n` +
      `s = root.create(baseCOMP, '${SANDBOX.slice(1)}')\n` +
      `s.nodeX = 0\n` +
      `s.nodeY = min(ys or [0]) - 1200\n` +
      // Probes never cook, so device operators don't open anything
      `s.allowCooking = False`
    );
  });
  after(async () => {
    if (!guard.ok) return;
    // Timed on the UI clock, so it still happens while the timeline is paused
    await td.exec(`if op('${SANDBOX}'):\n    run("op('${SANDBOX}').destroy() if op('${SANDBOX}') else None", delayRef=op('/ui'), delayFrames=2)`);
  });

  test("the extraction finds what it should", () => {
    assert.ok(typeNames().size > 100, "too few operator type names found");
    const uses = parUses();
    assert.ok(uses.length > 100, "too few parameter uses tied to a type");
    assert.ok(uses.some((u) => u.value !== undefined), "no string values found");
  });

  test("every operator type named exists", async () => {
    const names = typeNames();
    const families = `(${FAMILY.split("|").map((f) => `'${f}'`).join(", ")})`;
    const missing = await td.eval<Record<string, string[]>>(
      `(lambda td, difflib, names: {n: difflib.get_close_matches(n, [t for t in dir(td) if t.endswith(${families})], 3, 0.6) ` +
      `for n in names if not isinstance(getattr(td, n, None), type)})` +
      `(__import__('td'), __import__('difflib'), ${JSON.stringify([...names.keys()])})`
    );
    const report = Object.entries(missing).map(([n, alike]) => `${n} (${names.get(n)}; closest: ${alike.join(", ") || "none"})`);
    assert.deepEqual(report, [], `not operator types in TouchDesigner:\n${report.join("\n")}`);
  });

  test("every parameter set on a known type exists, and menus get one of their items", async () => {
    const uses = parUses();
    const byType: Record<string, string[]> = {};
    for (const u of uses) (byType[u.type] ??= []).includes(u.par) || byType[u.type].push(u.par);
    const found = await td.call<Record<string, Record<string, { missing?: string[]; menu?: string[] }>>>(
      PAR_CHECK,
      `check(__import__('td'), __import__('difflib'), op('${SANDBOX}'), ${JSON.stringify(byType)})`,
      "<guides>"
    );
    const report: string[] = [];
    for (const u of uses) {
      const info = found[u.type]?.[u.par];
      if (info?.missing) {
        report.push(`${u.type}.par.${u.par} (${u.where}; closest: ${info.missing.join(", ") || "none"})`);
      } else if (info?.menu && u.value !== undefined && !info.menu.includes(u.value)) {
        report.push(`${u.type}.par.${u.par} = '${u.value}' (${u.where}; items: ${info.menu.join(", ")})`);
      }
    }
    assert.deepEqual(report, [], `not parameters of their operator, or not items of their menu:\n${report.join("\n")}`);
  });
});
