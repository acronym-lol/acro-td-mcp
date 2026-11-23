// Phase 4 against the test TouchDesigner: td_op's parameter details and types, td_set_par's map,
// td_dat (including a file-synced DAT's line endings), td_perf and td_help's live members.
// Skipped unless the guard in lib/guard.ts passes. Run: ACRO_TD_LIVE=1 npm run test:live
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

describe("live: parameters, DATs and performance", { skip }, () => {
  let td: TD;
  let mcp: McpSession;
  let follow: boolean;
  let dir: string;

  const call = async (tool: string, args: Record<string, unknown>) => {
    const reply = await mcp.call(tool, args);
    assert.equal(reply.isError, false, `${tool}: ${reply.text}`);
    return reply.text.startsWith("{") ? JSON.parse(reply.text) : reply.text;
  };

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    follow = await td.eval<boolean>("bool(op('/AcroMCP').par.Follow)");
    await td.exec("op('/AcroMCP').par.Follow = False");
    dir = mkdtempSync(join(tmpdir(), "acro-td-mcp-dat-")).replace(/\\/g, "/");
    writeFileSync(`${dir}/lf.py`, "HOST = 'old-host'\nPORT = 9000\n# old-host is the rack PC\n");
    writeFileSync(`${dir}/crlf.py`, "A = 1\r\nB = 2\r\n");
    await resetSandbox(td);
    await td.exec(
      `b = op('${SANDBOX}')\nb.create(noiseTOP, 'noise1')\nb.create(glslTOP, 'glsl1')\n` +
      `for n in ('lf', 'crlf'):\n    t = b.create(textDAT, n)\n    t.par.file = '${dir}/' + n + '.py'\n    t.par.syncfile = True\n` +
      `tb = b.create(tableDAT, 'tab')\ntb.text = 'a\\tb\\n1\\t2\\n3\\t4'`
    );
    await td.waitFrames(5);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await td.exec(`op('/AcroMCP').par.Follow = ${follow ? "True" : "False"}`);
    await removeSandbox(td);
    rmSync(dir, { recursive: true, force: true });
  });

  test("td_op pars gives the details of matching parameters, menus included", async () => {
    const r = await call("td_op", { path: `${SANDBOX}/noise1`, pars: "resolution* type" });
    assert.deepEqual(Object.keys(r.pars).sort(), ["resolutionh", "resolutionw", "type"]);
    assert.equal(r.pars.resolutionw.label, "Resolution");
    assert.ok(r.pars.type.menu.some((m: string) => m.startsWith("harmonic")));
    const none = await mcp.call("td_op", { path: `${SANDBOX}/noise1`, pars: "resolutoin" });
    assert.equal(none.isError, true);
  });

  test("td_op type gives an operator type's parameters without one in the scene", async () => {
    const before = await td.eval<number>("len(op('/AcroMCP').children)");
    const r = await call("td_op", { type: "blurTOP", pars: "size" });
    assert.equal(r.family, "TOP");
    assert.equal(r.pars.size.default, 7);
    const pages = await call("td_op", { type: "blurTOP" });
    assert.ok(pages.pages.Blur && "size" in pages.pages.Blur);
    await td.waitFrames(6);
    assert.equal(await td.eval<number>("len(op('/AcroMCP').children)"), before, "the probe is gone");
    const bad = await mcp.call("td_op", { type: "blurTOOP" });
    assert.match(bad.text, /Closest: blurTOP/);
  });

  test("td_set_par sets a map in one undo step: values, menu labels, expressions, reset, unbind", async () => {
    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const r = await call("td_set_par", { path: `${SANDBOX}/noise1`, pars: { period: 3, type: "Harmonic", amp: { expr: "0.25 * 2" }, seed: { reset: true } } });
    assert.deepEqual(r.set, { period: 3, type: "harmonic", amp: { expr: "0.25 * 2", value: 0.5 }, seed: 1 });
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);
    await call("td_set_par", { path: `${SANDBOX}/noise1`, pars: { amp: { unbind: true } } });
    assert.deepEqual(await td.eval(`[op('${SANDBOX}/noise1').par.amp.mode.name, op('${SANDBOX}/noise1').par.amp.eval()]`), ["CONSTANT", 0.5]);
  });

  test("td_set_par fills a sequence from a list of blocks", async () => {
    const r = await call("td_set_par", { path: `${SANDBOX}/glsl1`, pars: { vec: [{ name: "uTime", valuex: { expr: "absTime.seconds" } }, { name: "uSize", valuex: 2 }] } });
    assert.deepEqual(r.set, { vec: { blocks: 2 } });
    assert.deepEqual(await td.eval(`[op('${SANDBOX}/glsl1').par.vec0name.eval(), op('${SANDBOX}/glsl1').par.vec1name.eval(), op('${SANDBOX}/glsl1').par.vec1valuex.eval()]`),
      ["uTime", "uSize", 2]);
  });

  test("a failure in the map names what was set and what failed", async () => {
    const r = await mcp.call("td_set_par", { path: `${SANDBOX}/noise1`, pars: { period: 5, nope: 1 } });
    assert.equal(r.isError, true);
    assert.match(r.text, /set period, but these failed/);
    assert.equal(await td.eval<number>(`op('${SANDBOX}/noise1').par.period.eval()`), 5);
  });

  test("td_dat reads text by lines and tables by rows", async () => {
    const text = await call("td_dat", { path: `${SANDBOX}/lf`, range: [2, 3] });
    assert.deepEqual([text.lines, text.text], [3, "PORT = 9000\n# old-host is the rack PC"]);
    const table = await call("td_dat", { path: `${SANDBOX}/tab`, range: [2, 3] });
    assert.deepEqual(table.cells, [["1", "2"], ["3", "4"]]);
  });

  test("td_dat find and replace keeps a synced file's LF line endings", async () => {
    const r = await call("td_dat", { path: `${SANDBOX}/lf`, find: "old-host", replace: "new-host" });
    assert.equal(r.replaced, 2);
    assert.equal(readFileSync(`${dir}/lf.py`, "latin1"), "HOST = 'new-host'\nPORT = 9000\n# new-host is the rack PC\n");
    await td.waitFrames(10);
    assert.equal(readFileSync(`${dir}/lf.py`, "latin1"), "HOST = 'new-host'\nPORT = 9000\n# new-host is the rack PC\n",
      "TouchDesigner didn't rewrite it");
  });

  test("td_dat replaces a range of lines, and a CRLF file stays CRLF", async () => {
    await call("td_dat", { path: `${SANDBOX}/crlf`, range: [2, 2], text: "B = 3\nC = 4" });
    assert.equal(readFileSync(`${dir}/crlf.py`, "latin1"), "A = 1\r\nB = 3\r\nC = 4\r\n");
  });

  test("td_dat is one undo step that undo and redo replay, and finding nothing is a failed call", async () => {
    const before = await td.eval<string>(`op('${SANDBOX}/tab').text`);
    await call("td_dat", { path: `${SANDBOX}/tab`, text: "x\ty\n5\t6" });
    assert.equal(await td.eval<string>("str(ui.undo.undoStack[0])"), "AcroMCP: td_dat");
    const step = async (which: string) => {
      await td.exec(`run("ui.undo.${which}()", delayRef=op('/ui'), delayFrames=2)`);
      await td.waitFrames(4);
    };
    await step("undo");
    assert.equal(await td.eval<string>(`op('${SANDBOX}/tab').text`), before);
    await step("redo");
    // A Table DAT reports its text with \r\n between rows
    assert.equal((await td.eval<string>(`op('${SANDBOX}/tab').text`)).replace(/\r\n/g, "\n"), "x\ty\n5\t6\n");
    const miss = await mcp.call("td_dat", { path: `${SANDBOX}/lf`, find: "nowhere", replace: "x" });
    assert.equal(miss.isError, true);
  });

  test("td_perf lists what cooks, slowest first", async () => {
    const r = await call("td_perf", { path: "/", top: 5 });
    assert.equal(typeof r.fps_target, "number");
    assert.ok(r.operators > 0);
    assert.ok(r.slowest.length <= 5);
    // Sorted on exact times; the reply rounds each to 0.001 ms, so allow that much out of order
    const costs: number[] = r.slowest.map((s: any) => s.cpu_ms + s.gpu_ms);
    costs.slice(1).forEach((c, i) => assert.ok(c <= costs[i] + 0.002, `slowest isn't slowest first: ${costs}`));
  });

  test("td_help live lists a class's members from the running TouchDesigner", async () => {
    const r = await call("td_help", { query: "Par", live: true });
    assert.match(r, /^# Par members/);
    assert.match(r, /- eval\(\)/);
  });
});
