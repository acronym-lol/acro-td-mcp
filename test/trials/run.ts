/**
 * Agent trials: Claude Code, headless, does a TouchDesigner task through this
 * checkout's MCP server, against the isolated test TouchDesigner only.
 *
 *   ACRO_TD_LIVE=1 node test/trials/run.ts [--only T01,T09] [--runs 3] [--from 2] [--label phase1]
 *                                          [--model claude-opus-5-5] [--effort xhigh]
 *   ACRO_TD_LIVE=1 node test/trials/run.ts --validate   (no agent: proves each check.py)
 *
 * Each trial gets its own COMP, /trials/<id>. It's rebuilt before each run and
 * left in place afterwards, so the last run's work stays in the scene to look at.
 * Raw transcripts go to results/ (gitignored), each with a .tox of the network the
 * run left; one summary row per run is appended to RESULTS.md. --from picks the
 * first run number, to finish a set that TouchDesigner didn't survive.
 */

import { spawn, execFileSync } from "node:child_process";
import { appendFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { defaultRegistryPath, readRegistry } from "../../src/client.ts";
import { CHECKOUT_ROOT, liveGuard, MODULE_DIR } from "../live/lib/guard.ts";
import type { TD } from "../live/lib/td.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const SPECS_DIR = join(HERE, "specs");
const RESULTS_DIR = join(HERE, "results");
const RESULTS_MD = join(HERE, "RESULTS.md");
const MEASURE = readFileSync(join(HERE, "measure.py"), "utf-8");
const SERVER = resolve(MODULE_DIR, "dist", "index.js");

const { values: opts } = parseArgs({
  options: {
    only: { type: "string" },
    runs: { type: "string", default: "1" },
    from: { type: "string", default: "1" },
    label: { type: "string", default: "dev" },
    model: { type: "string", default: "claude-opus-5-5" },
    // The user's own default (Opus at xhigh); pass --effort "" to use the CLI default
    effort: { type: "string", default: "xhigh" },
    validate: { type: "boolean", default: false },
    // Head-to-head: a JSON file {"name": "<server name>", "config": <mcpServers entry>} for another
    // MCP server. The agent gets only that server; AcroMCP stays in the scene to set up and judge.
    "mcp-server": { type: "string" },
    // A folder copied into the agent's workspace: a server's own CLAUDE.md, .claude/rules and
    // .claude/skills, as its makers set it up. The agent then also gets the Skill tool.
    kit: { type: "string" },
  },
});

const OTHER: { name: string; config: Record<string, unknown> } | null =
  opts["mcp-server"] ? JSON.parse(readFileSync(opts["mcp-server"], "utf-8")) : null;
const SERVER_NAME = OTHER?.name ?? "acro-td-mcp";

interface Spec {
  id: string;          // folder name, e.g. T09-fabric-pops
  short: string;       // T09
  rootName: string;    // T09_fabric_pops
  title: string;
  budgetUsd: number;
  timeoutMin: number;
  checkFrames: number;
  prompt: string;
  setup: string;
  check: string;
}

function loadSpecs(): Spec[] {
  const only = opts.only ? new Set(opts.only.split(",").map((s) => s.trim().toUpperCase())) : null;
  return readdirSync(SPECS_DIR)
    .filter((d) => /^T\d\d-/.test(d))
    .sort()
    .filter((d) => !only || only.has(d.slice(0, 3)))
    .map((id) => {
      const dir = join(SPECS_DIR, id);
      const meta = JSON.parse(readFileSync(join(dir, "spec.json"), "utf-8"));
      return {
        id,
        short: id.slice(0, 3),
        rootName: id.replace(/-/g, "_"),
        title: meta.title,
        budgetUsd: meta.budgetUsd ?? 2,
        timeoutMin: meta.timeoutMin ?? 12,
        checkFrames: meta.checkFrames ?? 0,
        prompt: readFileSync(join(dir, "prompt.md"), "utf-8").trim(),
        setup: readFileSync(join(dir, "setup.py"), "utf-8"),
        check: readFileSync(join(dir, "check.py"), "utf-8"),
      };
    });
}

const py = (v: unknown) => `__import__('json').loads(${JSON.stringify(JSON.stringify(v ?? null))})`;

/** Every trial's COMP name, in spec order: how /trials is laid out (measure.py organize). */
const ALL_ROOTS = readdirSync(SPECS_DIR).filter((d) => /^T\d\d-/.test(d)).sort().map((id) => id.replace(/-/g, "_"));

// --- One agent session ---------------------------------------------------------

interface Transcript {
  ok: boolean;              // the session started and the MCP server connected
  subtype: string;          // result subtype: success, error_max_budget_usd, timeout, ...
  finalText: string;
  toolCalls: number;
  byTool: Record<string, number>;
  toolErrors: number;
  turns: number;
  costUsd: number;
  tokens: { input: number; output: number; cacheRead: number; cacheWrite: number };
  wallSec: number;
}

function cleanEnv(): NodeJS.ProcessEnv {
  // Strip the parent session's variables so the trial runs as a fresh session
  const env: NodeJS.ProcessEnv = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (k === "CLAUDECODE" || k.startsWith("CLAUDE_")) continue;
    env[k] = v;
  }
  return env;
}

async function runAgent(spec: Spec, prompt: string, port: number, logPath: string): Promise<Transcript> {
  // A workspace with nothing in it, so no project CLAUDE.md or settings load
  const work = mkdtempSync(join(tmpdir(), "acro-td-trial-"));
  if (opts.kit) cpSync(opts.kit, work, { recursive: true });
  // The server sees a registry holding only the test TouchDesigner
  const regDir = join(work, "registry");
  mkdirSync(regDir);
  const instances = readRegistry(defaultRegistryPath()).filter((i) => i.port === port);
  writeFileSync(join(regDir, "acro-td-mcp-instances.json"), JSON.stringify({ instances }));
  const mcpPath = join(work, "mcp.json");
  writeFileSync(mcpPath, JSON.stringify({
    mcpServers: OTHER ? { [OTHER.name]: OTHER.config } : {
      "acro-td-mcp": {
        type: "stdio",
        command: process.execPath,
        args: [SERVER],
        env: { ACRO_TD_MCP_PORT: String(port), TEMP: regDir, TMP: regDir },
      },
    },
  }));

  const args = [
    "-p", "--output-format", "stream-json", "--verbose",
    "--strict-mcp-config", "--mcp-config", mcpPath,
    "--tools", opts.kit ? "Read,Skill" : "Read",
    "--allowedTools", `mcp__${SERVER_NAME},Read${opts.kit ? ",Skill" : ""}`,
    "--setting-sources", "project",
    // --setting-sources doesn't keep out ~/.claude/CLAUDE.md, and --safe-mode drops the MCP server too.
    // Without this, the baseline agents followed it and wrote notes into the user's vault through td_execute.
    // A kit's own CLAUDE.md sits at the workspace root, so only ~/.claude/CLAUDE.md is kept out then.
    // Auto memory off too: it made a memory folder in ~/.claude/projects for every run, and the T12 agent
    // spent a call trying to read a MEMORY.md.
    "--settings", JSON.stringify({
      claudeMdExcludes: [opts.kit ? "**/.claude/CLAUDE.md" : "**/CLAUDE.md"], autoMemoryEnabled: false,
    }),
    ...(opts.kit ? [] : ["--disable-slash-commands"]),
    "--no-session-persistence",
    "--max-budget-usd", String(spec.budgetUsd),
    "--model", opts.model!,
  ];
  if (opts.effort) args.push("--effort", opts.effort);

  const t: Transcript = {
    ok: false, subtype: "no result", finalText: "", toolCalls: 0, byTool: {}, toolErrors: 0, turns: 0, costUsd: 0,
    tokens: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, wallSec: 0,
  };
  const started = Date.now();
  const env = { ...cleanEnv(), CLAUDE_CODE_DISABLE_AUTO_MEMORY: "1" };
  const child = spawn(process.env.CLAUDE_BIN ?? "claude", args, { cwd: work, env, stdio: ["pipe", "pipe", "pipe"] });
  child.stdin.end(prompt);

  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    if (process.platform === "win32" && child.pid) {
      try { execFileSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" }); } catch { /* gone */ }
    } else child.kill("SIGKILL");
  }, spec.timeoutMin * 60_000);

  let buf = "";
  let stderr = "";
  child.stderr.on("data", (d) => { stderr += d; });
  child.stdout.on("data", (d) => {
    buf += d;
    let nl: number;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      appendFileSync(logPath, line + "\n");
      let ev: any;
      try { ev = JSON.parse(line); } catch { continue; }
      if (ev.type === "system" && ev.subtype === "init") {
        const server = (ev.mcp_servers ?? []).find((s: any) => s.name === SERVER_NAME);
        t.ok = server?.status === "connected";
        if (!t.ok) console.log(`    MCP server status: ${server?.status ?? "missing"}`);
      } else if (ev.type === "assistant") {
        for (const c of ev.message?.content ?? []) {
          if (c.type !== "tool_use") continue;
          const name = String(c.name).replace(`mcp__${SERVER_NAME}__`, "");
          t.toolCalls++;
          t.byTool[name] = (t.byTool[name] ?? 0) + 1;
        }
      } else if (ev.type === "user") {
        for (const c of ev.message?.content ?? []) {
          if (c.type === "tool_result" && c.is_error) t.toolErrors++;
        }
      } else if (ev.type === "result") {
        t.subtype = ev.subtype ?? "success";
        t.finalText = typeof ev.result === "string" ? ev.result : "";
        t.turns = ev.num_turns ?? 0;
        t.costUsd = ev.total_cost_usd ?? 0;
        const u = ev.usage ?? {};
        t.tokens = {
          input: u.input_tokens ?? 0,
          output: u.output_tokens ?? 0,
          cacheRead: u.cache_read_input_tokens ?? 0,
          cacheWrite: u.cache_creation_input_tokens ?? 0,
        };
      }
    }
  });

  const code: number = await new Promise((res) => child.on("close", (c) => res(c ?? -1)));
  clearTimeout(timer);
  t.wallSec = Math.round((Date.now() - started) / 1000);
  if (timedOut) t.subtype = "timeout";
  if (code !== 0 && t.subtype === "no result") {
    console.log(`    claude exited with ${code}: ${stderr.trim().slice(0, 500)}`);
  }
  // The workspace holds a copy of the registry, session token included
  try { rmSync(work, { recursive: true, force: true }); } catch { /* still locked; the OS clears temp */ }
  return t;
}

// --- One trial run -----------------------------------------------------------

interface Verdict { passed: boolean; notes: string[]; metrics?: Record<string, unknown> }

async function safeCall<T>(td: TD, source: string, call: string, file: string, fallback: T): Promise<T> {
  try {
    return await td.call<T>(source, call, file);
  } catch (err) {
    console.log(`    ${file}: ${(err as Error).message.split("\n")[0]}`);
    return fallback;
  }
}

function git(...args: string[]): string {
  return execFileSync("git", ["-C", CHECKOUT_ROOT, ...args], { encoding: "utf-8" }).trim();
}

/** A fresh root with the spec's setup applied. Destroy and create happen on different frames. */
async function prepare(td: TD, spec: Spec, index: number): Promise<{ root: string; store: Record<string, unknown> }> {
  await td.call(MEASURE, `clear(${py(spec.rootName)})`, "measure.py");
  await td.waitFrames(2);
  const root = await td.call<string>(MEASURE, `create(${py(spec.rootName)}, ${index})`, "measure.py");
  const store = (await td.call<Record<string, unknown> | null>(spec.setup, `setup(op(${py(root)}))`, "setup.py")) ?? {};
  await td.waitFrames(3);
  await organize(td);
  return { root, store };
}

/** Lay /trials out tidily, so each run's COMP is easy to find. */
async function organize(td: TD) {
  await safeCall(td, MEASURE, `organize(${py(ALL_ROOTS)})`, "measure.py", false);
}

/** Run check.py: sample() if it has one, wait checkFrames, then check(). */
async function judge(td: TD, spec: Spec, root: string, store: Record<string, unknown>): Promise<Verdict> {
  if (/^def sample\(/m.test(spec.check)) {
    const sampled = await safeCall<Record<string, unknown>>(td, spec.check, `sample(op(${py(root)}), ${py(store)})`, "check.py", {});
    store = { ...store, ...sampled };
    await td.waitFrames(Math.max(spec.checkFrames, 1), 60_000);
  }
  return safeCall<Verdict>(td, spec.check, `check(op(${py(root)}), ${py(store)})`, "check.py",
    { passed: false, notes: ["check.py raised"] });
}

/** No agent: the check must fail on the untouched setup and pass on solution.py. */
async function validate(td: TD, spec: Spec, index: number): Promise<boolean> {
  const { root, store } = await prepare(td, spec, index);
  const before = await judge(td, spec, root, { ...store, answer: "" });
  const solution = readFileSync(join(SPECS_DIR, spec.id, "solution.py"), "utf-8");
  const extra = await td.call<Record<string, unknown>>(solution, `solve(op(${py(root)}))`, "solution.py");
  await td.waitFrames(5);
  const after = await judge(td, spec, root, { ...store, answer: "", ...extra });
  const ok = !before.passed && after.passed;
  console.log(`${ok ? "ok  " : "BAD "} ${spec.id}`);
  console.log(`       untouched: ${before.passed ? "PASSED (should fail)" : "fails"}: ${before.notes.join("; ")}`);
  console.log(`       solved:    ${after.passed ? "passes" : "FAILED (should pass)"}: ${after.notes.join("; ")}`);
  return ok;
}

async function runOnce(td: TD, port: number, spec: Spec, index: number, run: number, meta: Record<string, string>) {
  console.log(`\n${spec.id}  run ${run}: ${spec.title}`);

  const { root, store } = await prepare(td, spec, index);
  await td.call(MEASURE, "snapshot()", "measure.py");

  const runId = `${new Date().toISOString().replace(/[:.]/g, "-")}_${spec.short}_${opts.label}_${run}`;
  mkdirSync(RESULTS_DIR, { recursive: true });
  const logPath = join(RESULTS_DIR, `${runId}.jsonl`);
  const prompt = spec.prompt.replaceAll("{{root}}", root);
  const t = await runAgent(spec, prompt, port, logPath);
  console.log(`    ${t.subtype}: ${t.toolCalls} tool calls (${t.toolErrors} errors), ${t.turns} turns, $${t.costUsd.toFixed(2)}, ${t.wallSec}s`);

  // TouchDesigner may not have survived the run
  try { await td.waitFrames(5); } catch (err) {
    console.log(`    TouchDesigner isn't responding: ${(err as Error).message}`);
    return { aborted: true };
  }

  const verdict = await judge(td, spec, root, { ...store, answer: t.finalText });
  // The next run rebuilds the COMP, and a later crash loses the scene, so keep this run's network
  const toxPath = logPath.replace(/\.jsonl$/, ".tox").replace(/\\/g, "/");
  const saved = await safeCall<boolean>(td, `def save(path, tox):\n    op(path).save(tox)\n    return True\n`,
    `save(${py(root)}, ${py(toxPath)})`, "save.py", false);
  if (!saved) console.log(`    couldn't save the network to ${toxPath}`);
  const tidy = await safeCall<Record<string, any>>(td, MEASURE, `tidy(${py(root)})`, "measure.py", {});
  const problems = await safeCall<Record<string, string>>(td, MEASURE, `problems(${py(root)})`, "measure.py", {});
  const leakage = await safeCall<Record<string, any> | null>(td, MEASURE, "leakage()", "measure.py", null);
  await organize(td);
  let toeUnchanged = true;
  try { git("diff", "--quiet", "--", "AcroCore.toe"); } catch { toeUnchanged = false; }

  const passed = Boolean(verdict.passed) && t.ok && toeUnchanged;
  console.log(`    ${passed ? "PASS" : "FAIL"}  ${verdict.notes.join("; ")}`);
  if (!tidy.tidy) console.log(`    untidy: ${JSON.stringify(tidy)}`);
  if (leakage?.count) console.log(`    changed outside ${root}: ${JSON.stringify(leakage)}`);
  if (!toeUnchanged) console.log("    AcroCore.toe changed on disk: the project was saved during the run");

  const summary = {
    runId, trial: spec.id, run, label: opts.label, server: SERVER_NAME, model: opts.model, effort: opts.effort, ...meta, root, passed, verdict, transcript: { ...t, finalText: t.finalText.slice(0, 2000) },
    tidy, problems, leakage, toeUnchanged,
  };
  appendFileSync(join(RESULTS_DIR, "summary.jsonl"), JSON.stringify(summary) + "\n");

  const cell = (s: string) => s.replace(/\|/g, "\\|").replace(/\n/g, " ");
  const row = [
    meta.date, opts.label, meta.commit, opts.effort ? `${opts.model} (${opts.effort})` : opts.model, meta.tdBuild, spec.short, passed ? "pass" : "**fail**",
    t.toolCalls, t.toolErrors, t.turns, `$${t.costUsd.toFixed(3)}`, `${t.wallSec}s`,
    tidy.tidy ? "yes" : `no (${tidy.overlaps ?? "?"} overlaps)`, leakage?.count ?? "?",
    cell(t.subtype === "success" ? verdict.notes.join("; ") : `${t.subtype}. ${verdict.notes.join("; ")}`),
  ];
  appendFileSync(RESULTS_MD, `| ${row.join(" | ")} |\n`);
  return { aborted: false };
}

// --- Main ----------------------------------------------------------------------

const guard = await liveGuard();
if (!guard.ok) {
  console.error(`Not running trials: ${guard.reason}`);
  process.exit(1);
}
const { td, port } = guard;

const specs = loadSpecs();
if (specs.length === 0) {
  console.error("No trials match --only");
  process.exit(1);
}

let commit = git("rev-parse", "--short", "HEAD");
if (git("status", "--porcelain", "--", "modules/acro-td-mcp/src", "modules/acro-td-mcp/scripts", "modules/acro-td-mcp/dist")) commit += "+dirty";
const meta = {
  date: new Date().toISOString().slice(0, 10),
  commit,
  tdBuild: await td.eval<string>("app.build"),
};
if (!existsSync(RESULTS_MD)) throw new Error("RESULTS.md is missing");

await td.call(MEASURE, "ensureTrials()", "measure.py");
// AcroMCP's Follow would move the network editor during setup and checks; the other server has its own
if (OTHER) await td.exec("op('/AcroMCP').par.Follow = False");
const allSpecs = readdirSync(SPECS_DIR).filter((d) => /^T\d\d-/.test(d)).sort();

if (opts.validate) {
  let bad = 0;
  for (const spec of specs) if (!(await validate(td, spec, allSpecs.indexOf(spec.id)))) bad++;
  process.exit(bad ? 1 : 0);
}

const runs = Number(opts.runs);
for (const spec of specs) {
  for (let run = Number(opts.from); run <= runs; run++) {
    const { aborted } = await runOnce(td, port, spec, allSpecs.indexOf(spec.id), run, meta);
    if (aborted) process.exit(2);
  }
}
