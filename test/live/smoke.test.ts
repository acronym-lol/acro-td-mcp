// Live smoke tests: the built server against the isolated test TouchDesigner.
// Skipped unless the guard in lib/guard.ts passes. Run: ACRO_TD_LIVE=1 npm run test:live
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;
if (guard.ok && guard.notes.length) console.log(`# ${guard.notes.join("\n# ")}`);

describe("live: smoke", { skip }, () => {
  let td: TD;
  let mcp: McpSession;

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    await resetSandbox(td);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await removeSandbox(td);
  });

  test("td_health reports the running build", async () => {
    const reply = await mcp.call("td_health");
    assert.equal(reply.isError, false, reply.text);
    const build = await td.eval<string>("app.build");
    assert.match(reply.text, new RegExp(build.replace(".", "\\.")));
  });

  test("td_execute evaluates an expression", async () => {
    const reply = await mcp.call("td_execute", { code: "1+1" });
    assert.equal(reply.isError, false, reply.text);
    assert.match(reply.text, /"result": 2/);
  });

  test("td_children sees an operator made in the sandbox", async () => {
    await td.exec(`op('${SANDBOX}').create(noiseTOP, 'noise1')`);
    const reply = await mcp.call("td_children", { path: SANDBOX });
    assert.equal(reply.isError, false, reply.text);
    assert.match(reply.text, /noise1/);
  });

  test("AcroMCP costs next to nothing while idle", async () => {
    // Over 300 frames with no request in flight, only the Web Server DAT may cook.
    // It polls for requests every frame while active, like TD's other network
    // DATs; that poll measured about 0.005 ms a frame (test/live/PROBES.md).
    // Every snapshot and sample is taken from a deferred run(), never while a
    // request is being served. run(delayFrames=N) lands N-1 frames later.
    const cooks = "{o.path: o.totalCooks for o in [op('/AcroMCP')] + op('/AcroMCP').findChildren()}";
    await td.exec(
      "op('/').store('mcp_idle_probe', {'samples': []})\n" +
      `run("op('/').fetch('mcp_idle_probe').update(before=${cooks}, f0=absTime.frame)", delayFrames=3)\n` +
      "for k in range(13, 304, 10):\n" +
      "    run(\"op('/').fetch('mcp_idle_probe')['samples'].append(op('/AcroMCP/webserver').cpuCookTime)\", delayFrames=k)\n" +
      `run("op('/').fetch('mcp_idle_probe').update(after=${cooks}, f1=absTime.frame)", delayFrames=304)`
    );
    const fps = await td.fps();
    await new Promise((r) => setTimeout(r, (304 / fps) * 1000 + 1500));
    const probe = await td.eval<{
      before: Record<string, number>; after?: Record<string, number>; f0: number; f1?: number; samples: number[];
    }>("op('/').fetch('mcp_idle_probe')");
    await td.exec("op('/').unstore('mcp_idle_probe')");

    assert.ok(probe.after, "the delayed snapshot never ran");
    const frames = (probe.f1 ?? 0) - probe.f0;
    assert.ok(frames >= 300, `only ${frames} frames passed (f0=${probe.f0}, f1=${probe.f1})`);

    const cooked = Object.keys(probe.before).filter((p) => probe.after![p] !== probe.before[p]);
    assert.deepEqual(cooked.filter((p) => p !== "/AcroMCP/webserver"), [], `cooked while idle: ${cooked.join(", ")}`);

    const sorted = [...probe.samples].sort((a, b) => a - b);
    const median = sorted[Math.floor(sorted.length / 2)];
    assert.ok(median < 0.05, `the webserver's idle cook takes ${median} ms a frame (median of ${sorted.length})`);
  });
});
