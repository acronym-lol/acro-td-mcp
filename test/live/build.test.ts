// Phase 3 against the test TouchDesigner: td_build, td_arrange, the check after writes, td_children filters,
// td_layout's clear spot and td_editor. Skipped unless the guard in lib/guard.ts passes.
// Run: ACRO_TD_LIVE=1 npm run test:live
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

interface Box { name: string; x: number; y: number; w: number; h: number; dock: string | null; inputs: string[] }

describe("live: td_build and td_arrange", { skip }, () => {
  let td: TD;
  let mcp: McpSession;
  let follow: boolean;

  const call = async (tool: string, args: Record<string, unknown>) => {
    const reply = await mcp.call(tool, args);
    assert.equal(reply.isError, false, `${tool}: ${reply.text}`);
    return JSON.parse(reply.text);
  };
  /** Every operator in a network with its box, dock host and inputs, read directly from TD. */
  const boxes = (net: string) => td.eval<Box[]>(
    `[{'name': c.name, 'x': c.nodeX, 'y': c.nodeY, 'w': c.nodeWidth, 'h': c.nodeHeight,
       'dock': c.dock.name if c.dock else None, 'inputs': [i.name for i in c.inputs]} for c in op('${net}').children]`);
  const overlaps = (bs: Box[]) => {
    const found: string[] = [];
    for (let i = 0; i < bs.length; i++) for (let j = i + 1; j < bs.length; j++) {
      const a = bs[i], b = bs[j];
      if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) found.push(`${a.name}/${b.name}`);
    }
    return found;
  };
  const fresh = async (name: string) => {
    await td.exec(`n = op('${SANDBOX}').op('${name}')\nif n: n.destroy()`);
    await td.waitFrames(2);
    await td.exec(`c = op('${SANDBOX}').create(baseCOMP, '${name}')\nc.nodeX = 0`);
    return `${SANDBOX}/${name}`;
  };

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    follow = await td.eval<boolean>("bool(op('/AcroMCP').par.Follow)");
    await td.exec("op('/AcroMCP').par.Follow = False");
    await resetSandbox(td);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await td.exec(`op('/AcroMCP').par.Follow = ${follow ? "True" : "False"}`);
    await removeSandbox(td);
  });

  test("td_build makes, sets and wires a chain: tidy, one undo step, safe to run again", async () => {
    const net = await fresh("b1");
    const ops = [
      { name: "noise1", type: "noiseTOP", pars: { period: 4, type: "Harmonic", resolutionw: 320 } },
      { name: "level1", type: "levelTOP", inputs: ["noise1"], pars: { opacity: { expr: "0.5" } } },
      { name: "glsl1", type: "glslTOP", inputs: ["level1"] },
      { name: "out1", type: "nullTOP", inputs: ["glsl1"] },
    ];
    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const reply = await call("td_build", { parent: net, ops });
    assert.deepEqual(reply.created, ["noise1", "level1", "glsl1", "out1"]);
    assert.equal(reply.check, undefined, JSON.stringify(reply.check));
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);

    assert.deepEqual(await td.eval(`[op('${net}/noise1').par.period.eval(), op('${net}/noise1').par.type.eval(), op('${net}/level1').par.opacity.expr]`),
      [4, "harmonic", "0.5"]);
    const bs = await boxes(net);
    const by = Object.fromEntries(bs.map((b) => [b.name, b]));
    assert.deepEqual(overlaps(bs), []);
    assert.deepEqual([by.level1.inputs, by.glsl1.inputs, by.out1.inputs], [["noise1"], ["level1"], ["glsl1"]]);
    assert.ok(by.noise1.x < by.level1.x && by.level1.x < by.glsl1.x && by.glsl1.x < by.out1.x, "runs left to right");
    assert.equal(by.noise1.y, by.out1.y, "a chain stays level");
    for (const d of bs.filter((b) => b.dock === "glsl1")) {
      assert.ok(d.y + d.h <= by.glsl1.y && by.glsl1.y - (d.y + d.h) <= 40, `${d.name} sits right under glsl1`);
    }

    const again = await call("td_build", { parent: net, ops });
    assert.deepEqual(again.updated, ["noise1", "level1", "glsl1", "out1"]);
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), bs.length, "nothing duplicated");

    await td.exec(`run("ui.undo.undo()", delayRef=op('/ui'), delayFrames=2)`);
    await td.waitFrames(4);
    await td.exec(`run("ui.undo.undo()", delayRef=op('/ui'), delayFrames=2)`);
    await td.waitFrames(4);
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), 0, "two undos take back both builds");
  });

  test("a Button COMP keeps the name it was given, so a re-run updates it", async () => {
    const net = await fresh("b11");
    const first = await call("td_build", { parent: net, ops: [{ name: "play", type: "buttonCOMP" }] });
    assert.deepEqual(first.created, ["play"]);
    const again = await call("td_build", { parent: net, ops: [{ name: "play", type: "buttonCOMP" }] });
    assert.deepEqual(again.updated, ["play"]);
    assert.deepEqual(await td.eval(`[c.name for c in op('${net}').children if c.OPType == 'buttonCOMP']`), ["play"]);
  });

  test("td_build checks everything first and changes nothing when something is wrong", async () => {
    const net = await fresh("b2");
    for (const [ops, pattern] of [
      [[{ name: "a", type: "noiseTOOP" }], /Unknown operator type "noiseTOOP"\. Closest: noiseTOP/],
      [[{ name: "a", type: "noiseTOP" }, { name: "b", type: "nullTOP", inputs: ["nosuch"] }], /no operator nosuch to wire/],
      [[{ name: "a", type: "noiseTOP", inputs: ["/AcroMCP/view_select"] }], /in another network/],
      [[{ name: "bad name", type: "noiseTOP" }], /operator name/],
    ] as const) {
      const reply = await mcp.call("td_build", { parent: net, ops });
      assert.equal(reply.isError, true);
      assert.match(reply.text, pattern);
    }
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), 0);
    await td.exec(`op('${net}').create(noiseTOP, 'n')`);
    const clash = await mcp.call("td_build", { parent: net, ops: [{ name: "n", type: "constantTOP" }] });
    assert.match(clash.text, /already exists as a noiseTOP/);
  });

  test("a bad setting still builds, fails the call, and says what to fix", async () => {
    const net = await fresh("b3");
    const reply = await mcp.call("td_build", { parent: net, ops: [{ name: "n", type: "noiseTOP", pars: { resolution: 64, type: "nope" } }] });
    assert.equal(reply.isError, true);
    assert.match(reply.text, /created n, but some settings failed/);
    assert.match(reply.text, /Closest: resolutionw/);
    assert.match(reply.text, /no menu item "nope"/);
    assert.equal(await td.eval<boolean>(`op('${net}/n') is not None`), true);
  });

  test("td_build rewires: null leaves an input open and [] disconnects", async () => {
    const net = await fresh("b4");
    await call("td_build", { parent: net, ops: [
      { name: "a", type: "noiseTOP" }, { name: "b", type: "noiseTOP" },
      { name: "comp", type: "compositeTOP", inputs: ["a", "b"] },
    ] });
    assert.deepEqual(await td.eval(`[i.name for i in op('${net}/comp').inputs]`), ["a", "b"]);
    await call("td_build", { parent: net, ops: [{ name: "comp", inputs: ["b"] }] });
    assert.deepEqual(await td.eval(`[i.name for i in op('${net}/comp').inputs]`), ["b"]);
    await call("td_build", { parent: net, ops: [{ name: "comp", inputs: [] }] });
    assert.deepEqual(await td.eval(`[i.name for i in op('${net}/comp').inputs]`), []);
  });

  test("new operators fed by an existing one go just right of it", async () => {
    const net = await fresh("b5");
    await td.exec(`s = op('${net}').create(noiseTOP, 'src')\ns.nodeX, s.nodeY = 1000, 500`);
    await call("td_build", { parent: net, ops: [{ name: "blur1", type: "blurTOP", inputs: ["src"] }] });
    const [x, y] = await td.eval<number[]>(`[op('${net}/blur1').nodeX, op('${net}/blur1').nodeY]`);
    assert.equal(y, 500);
    assert.ok(x > 1130 && x < 1300, `blur1 at x=${x}`);
  });

  test("a td_execute that stacks operators gets a check, and td_arrange tidies them", async () => {
    const net = await fresh("b6");
    const messy = await call("td_execute", {
      code: "a = me.create(noiseTOP, 'n1')\nb = me.create(levelTOP, 'l1')\nb.inputConnectors[0].connect(a)\n" +
            "g = me.create(glslTOP, 'g1')\ng.inputConnectors[0].connect(b)\ng.nodeX, g.nodeY = 900, 600\n" +
            "for i in range(3):\n    me.create(textDAT, f'note{i}')",
      from_op: net,
    });
    assert.ok(messy.check?.layout?.[net]?.overlaps?.length, JSON.stringify(messy.check));
    assert.ok(messy.check.layout[net].at_origin.includes("n1"));
    assert.equal(messy.check.hint, "td_arrange tidies a network");

    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const arranged = await call("td_arrange", { path: net });
    assert.equal(arranged.arranged, 6);
    assert.equal(arranged.check, undefined, JSON.stringify(arranged.check));
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);
    const bs = await boxes(net);
    assert.deepEqual(overlaps(bs), []);
    const by = Object.fromEntries(bs.map((b) => [b.name, b]));
    assert.ok(by.n1.x < by.l1.x && by.l1.x < by.g1.x);
    for (const d of bs.filter((b) => b.dock === "g1")) assert.ok(by.g1.y - (d.y + d.h) <= 40, `${d.name} back under g1`);
    const lowestWired = Math.min(...["n1", "l1", "g1"].map((n) => by[n].y));
    assert.ok(by.note0.y < lowestWired, "unwired DATs go underneath");

    // A generator, so it has no missing-input error either
    const tidy = await call("td_execute", { code: "n = me.create(noiseTOP, 'tidy1')\nn.nodeX, n.nodeY = 3000, 3000", from_op: net });
    assert.equal(tidy.check, undefined, "a tidy write gets no check");
  });

  test("the check reports a new operator's errors at once", async () => {
    const net = await fresh("b7");
    const reply = await call("td_execute", {
      code: "s = me.create(selectTOP, 'sel')\ns.par.top = 'nothing_here'\ns.nodeX = 500",
      from_op: net,
    });
    assert.ok(reply.check?.errors?.[`${net}/sel`], JSON.stringify(reply.check));
  });

  test("td_arrange can tidy just some operators, keeping clear of the rest", async () => {
    const net = await fresh("b8");
    await td.exec(`k = op('${net}').create(constantTOP, 'keep')\nk.nodeX, k.nodeY = 0, 0\n` +
      `for i in range(3):\n    t = op('${net}').create(nullTOP, f'm{i}')\n    t.nodeX, t.nodeY = 10 * i, 10 * i`);
    await call("td_arrange", { path: net, ops: ["m0", "m1", "m2"] });
    const bs = await boxes(net);
    assert.deepEqual(overlaps(bs), []);
    assert.deepEqual(bs.find((b) => b.name === "keep")!.x, 0, "keep didn't move");
    const bad = await mcp.call("td_arrange", { path: net, ops: ["nope"] });
    assert.equal(bad.isError, true);
  });

  test("td_children filters by type and name, and wires come in signal order", async () => {
    const net = await fresh("b9");
    await call("td_build", { parent: net, ops: [
      { name: "out", type: "nullTOP", inputs: ["mid"] }, { name: "mid", type: "levelTOP", inputs: ["src"] },
      { name: "src", type: "noiseTOP" }, { name: "lfo", type: "lfoCHOP" },
    ] });
    const tops = await call("td_children", { path: net, type: "TOP", wires: true });
    assert.deepEqual(tops.children.map((c: any) => c.path.split("/").pop()), ["src", "mid", "out"]);
    assert.deepEqual(tops.children[1].inputs, ["src"]);
    const named = await call("td_children", { path: net, name: "l*" });
    assert.deepEqual(named.children.map((c: any) => c.path.split("/").pop()).sort(), ["lfo"]);
  });

  test("td_layout finds a clear spot of a given size", async () => {
    const net = await fresh("b10");
    await td.exec(`for i in range(4):\n    t = op('${net}').create(nullTOP, f'n{i}')\n    t.nodeX, t.nodeY = i * 200, 0`);
    const layout = await call("td_layout", { path: net, space: [300, 200] });
    assert.equal(layout.children.length, 4);
    const [x, y] = layout.empty;
    const spot = { name: "spot", x, y, w: 300, h: 200, dock: null, inputs: [] };
    assert.deepEqual(overlaps([...(await boxes(net)), spot]), []);
  });

  test("td_editor says what the network editor shows", async () => {
    const editor = await call("td_editor", {});
    assert.equal(typeof editor.network, "string");
    assert.ok(Array.isArray(editor.selected));
  });
});
