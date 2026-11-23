// Phase 1 against the test TouchDesigner: undo steps, failed calls, td_errors, td_op, td_execute's namespace.
// Skipped unless the guard in lib/guard.ts passes. Run: ACRO_TD_LIVE=1 npm run test:live
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

describe("live: basics", { skip }, () => {
  let td: TD;
  let mcp: McpSession;
  let follow: boolean;

  /** Undo or redo one step the way Edit > Undo does: on a later frame, outside any request. */
  async function step(which: "undo" | "redo") {
    await td.exec(`run("ui.undo.${which}()", delayRef=op('/ui'), delayFrames=2)`);
    await td.waitFrames(4);
  }
  const newest = () => td.eval<string>("str(ui.undo.undoStack[0]) if ui.undo.undoStack else ''");
  const depth = () => td.eval<number>("len(ui.undo.undoStack)");

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    // Follow moves the pane on every write; these tests don't need it
    follow = await td.eval<boolean>("bool(op('/AcroMCP').par.Follow)");
    await td.exec("op('/AcroMCP').par.Follow = False");
    await resetSandbox(td);
    await td.exec(`op('${SANDBOX}').create(noiseTOP, 'noise1')`);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await td.exec(`op('/AcroMCP').par.Follow = ${follow ? "True" : "False"}`);
    await removeSandbox(td);
  });

  describe("undo", () => {
    test("td_set_par is one undo step, and undo and redo work", async () => {
      await td.exec(`op('${SANDBOX}/noise1').par.period = 1`);
      const before = await depth();
      const reply = await mcp.call("td_set_par", { path: `${SANDBOX}/noise1`, name: "period", value: 4 });
      assert.equal(reply.isError, false, reply.text);
      assert.equal(await depth(), before + 1);
      assert.equal(await newest(), "AcroMCP: td_set_par");

      await step("undo");
      assert.equal(await td.eval<number>(`op('${SANDBOX}/noise1').par.period.eval()`), 1);
      await step("redo");
      assert.equal(await td.eval<number>(`op('${SANDBOX}/noise1').par.period.eval()`), 4);
    });

    test("a td_execute that builds three operators is one step, and undo removes all three", async () => {
      const before = await depth();
      const reply = await mcp.call("td_execute", {
        code: "for i in range(3):\n    me.create(constantTOP, f'u{i}')",
        from_op: SANDBOX,
      });
      assert.equal(reply.isError, false, reply.text);
      assert.equal(await depth(), before + 1);
      assert.equal(await newest(), "AcroMCP: td_execute");
      assert.equal(await td.eval<number>(`len(op('${SANDBOX}').findChildren(name='u*'))`), 3);

      await step("undo");
      assert.equal(await td.eval<number>(`len(op('${SANDBOX}').findChildren(name='u*'))`), 0);
    });

    test("reads add no undo steps", async () => {
      const before = await depth();
      for (const [tool, args] of [
        ["td_op", { path: `${SANDBOX}/noise1` }],
        ["td_execute", { code: `op('${SANDBOX}/noise1').par.period.eval()` }],
        ["td_errors", { path: SANDBOX }],
        ["td_get_par", { path: `${SANDBOX}/noise1`, name: "period" }],
      ] as const) {
        const reply = await mcp.call(tool, args);
        assert.equal(reply.isError, false, `${tool}: ${reply.text}`);
      }
      assert.equal(await depth(), before);
    });
  });

  describe("failed calls", () => {
    test("a Python exception is a failed call with a traceback that starts at the code", async () => {
      const reply = await mcp.call("td_execute", { code: "print('before')\nx = 1\ny = x / 0" });
      assert.equal(reply.isError, true);
      assert.match(reply.text, /File "<td_execute>", line 3/);
      assert.match(reply.text, /y = x \/ 0/);
      assert.match(reply.text, /ZeroDivisionError: division by zero/);
      assert.match(reply.text, /Printed before the error:\nbefore/);
      assert.doesNotMatch(reply.text, /AcroMCP\.py|acromcp_core/);
    });

    test("a missing operator is a failed call that names what's there", async () => {
      const reply = await mcp.call("td_op", { path: `${SANDBOX}/noise2` });
      assert.equal(reply.isError, true);
      assert.match(reply.text, /Operator not found: \/mcp_test\/noise2\. \/mcp_test has noise1/);
    });

    test("a wrong parameter name is a failed call with the closest names", async () => {
      const reply = await mcp.call("td_set_par", { path: `${SANDBOX}/noise1`, name: "resolution", value: 64 });
      assert.equal(reply.isError, true);
      assert.match(reply.text, /no parameter "resolution"\. Closest: .*resolutionw/);
    });
  });

  describe("td_execute", () => {
    test("functions and comprehensions see the code's names, and the last line is the result", async () => {
      const reply = await mcp.call("td_execute", { code: "n = 3\ndef sq(i):\n    return i * n\n[sq(i) for i in range(n)]" });
      assert.equal(reply.isError, false, reply.text);
      assert.deepEqual(JSON.parse(reply.text), { result: [0, 3, 6], type: "list" });
    });

    test("me, relative op() and parent() work from from_op", async () => {
      const inside = await mcp.call("td_execute", { code: "[me.path, parent().path]", from_op: `${SANDBOX}/noise1` });
      assert.equal(inside.isError, false, inside.text);
      assert.deepEqual(JSON.parse(inside.text).result, [`${SANDBOX}/noise1`, SANDBOX]);
      const relative = await mcp.call("td_execute", { code: "op('noise1').path", from_op: SANDBOX });
      assert.equal(JSON.parse(relative.text).result, `${SANDBOX}/noise1`);
      // Absolute paths and shortcuts still go to TouchDesigner's own op
      const absolute = await mcp.call("td_execute", { code: "[op('/AcroMCP').path, op.TDResources.path]", from_op: SANDBOX });
      assert.deepEqual(JSON.parse(absolute.text).result, ["/AcroMCP", "/sys/TDResources"]);
    });
  });

  describe("reads", () => {
    test("td_errors reports a failing Python callback and a shader's compile errors", async () => {
      await td.exec(
        `g = op('${SANDBOX}').create(glslTOP, 'badglsl')\n` +
        `g.par.pixeldat.eval().text = 'out vec4 fragColor;\\nvoid main(){ fragColor = undefinedThing; }'\n` +
        `d = op('${SANDBOX}').create(tableDAT, 'watched')\n` +
        `x = op('${SANDBOX}').create(datexecuteDAT, 'badcallback')\n` +
        `x.par.dat = 'watched'\n` +
        `x.par.tablechange = True\n` +
        `x.text = "def onTableChange(dat):\\n    raise ValueError('callback boom')\\n"`
      );
      await td.waitFrames(3);
      await td.exec(`op('${SANDBOX}/watched').appendRow(['poke'])`);
      await td.waitFrames(5);

      const reply = await mcp.call("td_errors", { path: SANDBOX });
      assert.equal(reply.isError, false, reply.text);
      const found = JSON.parse(reply.text) as { errors: Array<Record<string, any>> };
      const shader = found.errors.find((e) => e.path === `${SANDBOX}/badglsl`);
      const callback = found.errors.find((e) => e.path === `${SANDBOX}/badcallback`);
      assert.ok(shader, reply.text);
      assert.match(shader!.compile_errors.join("\n"), /undefinedThing/);
      assert.ok(callback, reply.text);
      assert.match(callback!.script_errors.join("\n"), /callback boom/);
      await td.exec(`for n in ('badglsl', 'badcallback', 'watched'):\n    op('${SANDBOX}/' + n).destroy()`);
    });

    test("td_op lists only changed parameters, with expressions, and is far smaller than all:true", async () => {
      await td.exec(`n = op('${SANDBOX}/noise1')\nn.par.amp = 0.75\nn.par.offset.expr = 'absTime.seconds * 0'`);
      const reply = await mcp.call("td_op", { path: `${SANDBOX}/noise1` });
      assert.equal(reply.isError, false, reply.text);
      const info = JSON.parse(reply.text);
      assert.equal(info.type, "noiseTOP");
      assert.deepEqual(info.res, [256, 256]);
      assert.equal(info.pars.amp, 0.75);
      assert.deepEqual(info.pars.offset, { expr: "absTime.seconds * 0", value: 0 });
      assert.ok(!("seed" in info.pars), "a default parameter was listed");

      const every = await mcp.call("td_op", { path: `${SANDBOX}/noise1`, all: true });
      assert.ok("seed" in JSON.parse(every.text).pars);
      assert.ok(reply.text.length < every.text.length * 0.4,
        `td_op is ${reply.text.length} bytes against ${every.text.length} for all:true`);
    });

    test("td_health says whether the timeline is playing", async () => {
      const reply = await mcp.call("td_health");
      const health = JSON.parse(reply.text);
      assert.equal(health.playing, await td.eval<boolean>("bool(root.time.play)"));
      assert.equal(typeof health.fps_target, "number");
      assert.match(health.samples_folder, /Samples$/);
    });
  });
});
