/**
 * Benchmark: what the MCP server costs the model (bytes it reads) and
 * TouchDesigner (time), against the isolated test TouchDesigner only.
 *
 *   ACRO_TD_LIVE=1 node test/bench/bench.ts [--label phase1] [--save-baseline]
 *
 * Writes results/<label>.json (gitignored) and, when baseline.json exists, prints
 * the phase gate against it. --save-baseline writes baseline.json instead.
 * Run it on an otherwise idle TouchDesigner: anything else cooking skews the frame times.
 */

import { existsSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { CHECKOUT_ROOT, liveGuard, MODULE_DIR } from "../live/lib/guard.ts";
import { modelBytes } from "../unit/helpers/model-bytes.ts";
import { removeSandbox, resetSandbox, spawnServer, type McpSession } from "../live/lib/sandbox.ts";
import type { TD } from "../live/lib/td.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const BASELINE = join(HERE, "baseline.json");
const { values: opts } = parseArgs({
  options: {
    label: { type: "string", default: "dev" },
    "save-baseline": { type: "boolean", default: false },
    calls: { type: "string", default: "30" },
  },
});

const median = (xs: number[]) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const pct = (xs: number[], p: number) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.min(s.length - 1, Math.floor(s.length * p))] : 0; };
const round = (x: number, d = 3) => Math.round(x * 10 ** d) / 10 ** d;

// Tools that only read; their latency is gated. td_set_par is timed but not gated.
const READS = new Set(["td_health", "td_op", "td_children", "td_errors", "td_layout",
  "td_view", "td_values", "td_guide"]);

function cases(s: string): [string, Record<string, unknown>][] {
  return [
    ["td_health", {}],
    ["td_execute", { code: "1 + 1" }],
    ["td_op", { path: `${s}/noise1` }],
    ["td_children", { path: s }],
    ["td_set_par", { path: `${s}/noise1`, pars: { period: 2 } }],
    ["td_errors", { path: s }],
    ["td_layout", { path: s }],
    ["td_view", { path: `${s}/out1`, size: "small" }],
    ["td_values", { path: `${s}/out1` }],
    ["td_guide", { topic: "operators" }],
  ];
}

async function sizes(port: number) {
  const startup: number[] = [];
  let toolsListBytes = 0;
  let modelToolBytes = 0;
  for (let i = 0; i < 5; i++) {
    const t0 = performance.now();
    const s = await spawnServer(port);
    const { tools } = await s.client.listTools();
    startup.push(performance.now() - t0);
    toolsListBytes = Buffer.byteLength(JSON.stringify({ instructions: s.client.getInstructions(), tools }));
    modelToolBytes = modelBytes(s.client.getInstructions() ?? "", tools);
    await s.close();
  }
  return {
    bundleBytes: statSync(resolve(MODULE_DIR, "dist", "index.js")).size,
    toolsListBytes,
    modelBytes: modelToolBytes,
    startupMs: round(median(startup), 1),
  };
}

async function latency(session: McpSession, sandbox: string) {
  const n = Number(opts.calls);
  const out: Record<string, { medianMs: number; p95Ms: number; replyBytes: number; errors: number }> = {};
  for (const [name, args] of cases(sandbox)) {
    const ms: number[] = [];
    const bytes: number[] = [];
    let errors = 0;
    for (let i = 0; i < n; i++) {
      const t0 = performance.now();
      const r = await session.call(name, args);
      ms.push(performance.now() - t0);
      bytes.push(Buffer.byteLength(JSON.stringify(r.content)));
      if (r.isError) errors++;
    }
    out[name] = { medianMs: round(median(ms), 2), p95Ms: round(pct(ms, 0.95), 2), replyBytes: median(bytes), errors };
  }
  return out;
}

/**
 * Wait about `frames` frames without talking to TouchDesigner, then check `done` (and only
 * then poll, once a second). td.waitFrames() polls every 20 ms, and each poll is a request:
 * an "idle" window measured that way had a request in about half its frames, so its median
 * cook time flipped between idle and request cost depending on timing.
 */
async function quietWait(td: TD, frames: number, done: () => Promise<boolean>, timeoutMs = 60_000) {
  const fps = (await td.fps()) || 60;
  await new Promise((r) => setTimeout(r, (frames / fps) * 1000 * 1.15 + 300));
  const deadline = Date.now() + timeoutMs;
  while (!(await done())) {
    if (Date.now() > deadline) throw new Error(`TouchDesigner didn't get through ${frames} frames in time`);
    await new Promise((r) => setTimeout(r, 1000));
  }
}

/** Per-frame times from a Perform CHOP recorded by a Trail CHOP, idle and during a burst of calls. */
async function frames(td: TD, session: McpSession, sandbox: string) {
  await td.exec(
    `s = op('${sandbox}')\n` +
    `p = s.create(performCHOP, 'perf')\n` +
    `p.par.msec = True\n` +
    `p.par.cpumsec = True\n` +
    `p.par.fps = False\n` +
    `t = s.create(trailCHOP, 'trail')\n` +
    `t.par.wlengthunit = 'frames'\n` +
    `t.par.wlength = 1800\n` +
    `t.inputConnectors[0].connect(p)\n` +
    // A CHOP Execute makes the trail cook every frame, viewed or not
    `x = s.create(chopexecuteDAT, 'keepcooking')\n` +
    `x.par.chop = t\n` +
    `x.par.valuechange = True\n` +
    `p.nodeX, t.nodeX, x.nodeX = 0, 200, 400`
  );
  const read = (n: number) => td.eval<{ msec: number[]; cpu: number[] }>(
    `{'msec': list(op('${sandbox}/trail')['msec'].vals[-${n}:]), 'cpu': list(op('${sandbox}/trail')['cpumsec'].vals[-${n}:])}`);
  const stats = (xs: number[]) => ({ median: round(median(xs)), p95: round(pct(xs, 0.95)), max: round(Math.max(...xs)) });

  const start = await td.frame();
  await quietWait(td, 620, async () => (await td.frame()) - start >= 620);
  const idle = await read(600);

  const f0 = await td.frame();
  for (let i = 0; i < 100; i++) await session.call("td_execute", { code: "1 + 1" });
  const f1 = await td.frame();
  await td.waitFrames(2);
  const burst = await read(Math.min(1800, f1 - f0 + 2));
  return {
    idle: { msec: stats(idle.msec), cpumsec: stats(idle.cpu) },
    burst: { frames: f1 - f0, msec: stats(burst.msec), cpumsec: stats(burst.cpu) },
  };
}

/** Which /AcroMCP operators cook over 300 idle frames, and the Web Server DAT's cook time. */
async function idleCooks(td: TD) {
  const cooks = "{o.path: o.totalCooks for o in [op('/AcroMCP')] + op('/AcroMCP').findChildren()}";
  await td.exec(
    "op('/').store('mcp_bench_idle', {'samples': []})\n" +
    `run("op('/').fetch('mcp_bench_idle').update(before=${cooks})", delayFrames=3)\n` +
    "for k in range(13, 304, 10):\n" +
    "    run(\"op('/').fetch('mcp_bench_idle')['samples'].append(op('/AcroMCP/webserver').cpuCookTime)\", delayFrames=k)\n" +
    `run("op('/').fetch('mcp_bench_idle').update(after=${cooks})", delayFrames=304)`);
  await quietWait(td, 310, () => td.eval<boolean>("'after' in op('/').fetch('mcp_bench_idle')"));
  const r = await td.eval<{ before: Record<string, number>; after: Record<string, number>; samples: number[] }>(
    "op('/').fetch('mcp_bench_idle')");
  await td.exec("op('/').unstore('mcp_bench_idle')");
  const cooked = Object.keys(r.after).filter((p) => r.after[p] !== r.before[p]).sort();
  return { cooked, webserverMedianMs: round(median(r.samples), 4) };
}

// --- Gate ---------------------------------------------------------------------

function gate(cur: any, base: any): boolean {
  const rows: [string, boolean, string][] = [];
  // Gated on what the model reads; the raw tools/list (titles, annotations, SDK fields) is shown, not gated
  rows.push(["tool bytes the model reads", cur.modelBytes <= base.modelBytes, `${cur.modelBytes} vs ${base.modelBytes}`]);
  console.log(`info  raw tools/list bytes: ${cur.toolsListBytes} vs ${base.toolsListBytes}`);
  for (const [name, t] of Object.entries<any>(cur.tools)) {
    const b = base.tools[name];
    if (!b) continue;
    // Replies carry live numbers (frames, times), so allow a little drift
    rows.push([`${name} reply bytes`, t.replyBytes <= b.replyBytes * 1.05, `${t.replyBytes} vs ${b.replyBytes}`]);
    if (READS.has(name)) {
      const frame = 1000 / cur.fps;
      rows.push([`${name} median latency`, t.medianMs <= b.medianMs + frame, `${t.medianMs} vs ${b.medianMs} ms (+1 frame allowed)`]);
    }
  }
  const newCooks = cur.idle.cooked.filter((p: string) => !base.idle.cooked.includes(p));
  rows.push(["no new idle cooks", newCooks.length === 0, newCooks.join(", ") || "none"]);
  const ws = cur.idle.webserverMedianMs, wsb = base.idle.webserverMedianMs;
  rows.push(["Web Server DAT idle cook", ws <= Math.max(wsb * 1.5, wsb + 0.01), `${ws} vs ${wsb} ms`]);
  // CPU time per frame: wall time (msec) includes waiting for the display when TD runs vsynced,
  // which it did on 2026-11-23 (idle msec 16.6 against 4.4 cpumsec) and not for the Phase 0 baseline
  const bm = cur.frames.burst.cpumsec.max, bbm = base.frames.burst.cpumsec.max;
  rows.push(["worst frame CPU in a 100-call burst", bm <= bbm * 1.2, `${bm} vs ${bbm} ms`]);
  console.log(`info  burst CPU median ${cur.frames.burst.cpumsec.median} vs ${base.frames.burst.cpumsec.median}, ` +
    `p95 ${cur.frames.burst.cpumsec.p95} vs ${base.frames.burst.cpumsec.p95}; idle CPU median ` +
    `${cur.frames.idle.cpumsec.median} vs ${base.frames.idle.cpumsec.median} ms`);

  for (const [what, ok, detail] of rows) console.log(`${ok ? "ok  " : "FAIL"}  ${what}: ${detail}`);
  return rows.every(([, ok]) => ok);
}

// --- Main ----------------------------------------------------------------------

const guard = await liveGuard();
if (!guard.ok) {
  console.error(`Not benchmarking: ${guard.reason}`);
  process.exit(1);
}
const { td, port } = guard;

let commit = execFileSync("git", ["-C", CHECKOUT_ROOT, "rev-parse", "--short", "HEAD"], { encoding: "utf-8" }).trim();
if (execFileSync("git", ["-C", CHECKOUT_ROOT, "status", "--porcelain", "--", "modules/acro-td-mcp/src",
  "modules/acro-td-mcp/scripts", "modules/acro-td-mcp/dist"], { encoding: "utf-8" }).trim()) commit += "+dirty";

console.log("Sizes and startup...");
const result: Record<string, unknown> = {
  label: opts.label,
  date: new Date().toISOString(),
  commit,
  tdBuild: await td.eval<string>("app.build"),
  fps: await td.fps(),
  ...(await sizes(port)),
};

const sandbox = await resetSandbox(td);
await td.exec(
  `s = op('${sandbox}')\n` +
  `n = s.create(noiseTOP, 'noise1')\n` +
  `o = s.create(nullTOP, 'out1')\n` +
  `o.inputConnectors[0].connect(n)\n` +
  `o.nodeX = 200`);
const session = await spawnServer(port);
try {
  console.log(`Latency (${opts.calls} calls per tool)...`);
  result.tools = await latency(session, sandbox);
  console.log("Frame times (600 idle frames, then 100 calls)...");
  result.frames = await frames(td, session, sandbox);
} finally {
  await session.close();
  await removeSandbox(td);
}
await td.waitFrames(5);
console.log("Idle cooks (300 frames)...");
result.idle = await idleCooks(td);

mkdirSync(join(HERE, "results"), { recursive: true });
const out = opts["save-baseline"] ? BASELINE : join(HERE, "results", `${opts.label}.json`);
writeFileSync(out, JSON.stringify(result, null, 2) + "\n");
console.log(JSON.stringify(result, null, 2));
console.log(`\nWrote ${out}`);

if (!opts["save-baseline"] && existsSync(BASELINE)) {
  console.log("\nGate against baseline.json:");
  const ok = gate(result, JSON.parse(readFileSync(BASELINE, "utf-8")));
  process.exit(ok ? 0 : 1);
}
