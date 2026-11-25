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

interface Box { name: string; type?: string; x: number; y: number; w: number; h: number; dock: string | null; inputs: string[] }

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
    `[{'name': c.name, 'type': c.OPType, 'x': c.nodeX, 'y': c.nodeY, 'w': c.nodeWidth, 'h': c.nodeHeight,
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

  /** Each annotation in a network: its box, settings, and the operators TD says it encloses. */
  const frames = (net: string) => td.eval<Array<{ name: string; x: number; y: number; w: number; h: number;
    mode: string; title: string; body: string; encloses: string[] }>>(
    `[{'name': a.name, 'x': a.nodeX, 'y': a.nodeY, 'w': a.nodeWidth, 'h': a.nodeHeight, 'mode': a.par.Mode.eval(),
       'title': a.par.Titletext.eval(), 'body': a.par.Bodytext.eval(),
       'encloses': sorted(o.name for o in a.enclosedOPs)} for a in op('${net}').children if a.OPType == 'annotateCOMP']`);
  const hostsOf = async (net: string) => (await boxes(net)).filter((b) => !b.dock && b.type !== "annotateCOMP");

  test("td_build frames each group with an annotation, in one undo step, and a re-run updates it", async () => {
    const net = await fresh("b12");
    const ops = [
      { name: "noise1", type: "noiseTOP" },
      { name: "level1", type: "levelTOP", inputs: ["noise1"] },
      { name: "glsl1", type: "glslTOP", inputs: ["level1"] },
      { name: "out1", type: "nullTOP", inputs: ["glsl1"] },
    ];
    const annotate = [
      { title: "Source", body: "Noise, levelled. Period sets the scale.", ops: ["noise1", "level1"] },
      { title: "Look", ops: ["glsl1", "out1"] },
    ];
    // Making an annotation ends TD's open undo block (PROBES.md, Annotations); still one step
    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const first = await call("td_build", { parent: net, ops, annotate });
    assert.deepEqual(first.annotated, ["annot_source", "annot_look"]);
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);
    await td.exec(`run("ui.undo.undo()", delayRef=op('/ui'), delayFrames=2)`);
    await td.waitFrames(4);
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), 0, "one undo takes it all back");

    const reply = await call("td_build", { parent: net, ops, annotate });
    assert.equal(reply.check, undefined, JSON.stringify(reply.check));

    const fs = Object.fromEntries((await frames(net)).map((f) => [f.name, f]));
    assert.deepEqual(Object.keys(fs).sort(), ["annot_look", "annot_source"]);
    assert.equal(fs.annot_source.mode, "annotate");
    assert.equal(fs.annot_source.title, "Source");
    assert.equal(fs.annot_source.body, "Noise, levelled. Period sets the scale.");
    assert.deepEqual(fs.annot_source.encloses, ["level1", "noise1"]);
    // The GLSL TOP's docked DATs sit inside its frame too
    assert.ok(fs.annot_look.encloses.includes("glsl1") && fs.annot_look.encloses.includes("out1"),
      JSON.stringify(fs.annot_look.encloses));
    assert.ok(!fs.annot_look.encloses.includes("noise1"));
    const [a, b] = [fs.annot_source, fs.annot_look];
    assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, "frames don't overlap");
    assert.deepEqual(overlaps(await hostsOf(net)), []);

    const count = await td.eval<number>(`len(op('${net}').children)`);
    const again = await call("td_build", { parent: net, ops, annotate: [{ title: "Source", body: "Changed.", ops: ["noise1", "level1"] }] });
    assert.deepEqual(again.annotated, ["annot_source"]);
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), count, "nothing duplicated");
    assert.equal((await frames(net)).find((f) => f.name === "annot_source")!.body, "Changed.");

    const bad = await mcp.call("td_build", { parent: net, ops, annotate: [{ title: "X", ops: ["nosuch"] }] });
    assert.equal(bad.isError, true);
    assert.match(bad.text, /no operator nosuch/);
  });

  test("with Annotate off, td_build skips annotations and says so", async () => {
    const net = await fresh("b13");
    await td.exec("op('/AcroMCP').par.Annotate = False");
    try {
      const reply = await call("td_build", { parent: net, ops: [{ name: "n", type: "noiseTOP" }],
        annotate: [{ title: "Noise", ops: ["n"] }] });
      assert.match(reply.annotate, /skipped/);
      assert.deepEqual(await frames(net), []);
    } finally {
      await td.exec("op('/AcroMCP').par.Annotate = True");
    }
  });

  test("td_arrange keeps each annotation's operators inside it", async () => {
    const net = await fresh("b14");
    await td.exec(
      `n = op('${net}')\n` +
      `a = n.create(noiseTOP, 'a'); b = n.create(levelTOP, 'b'); c = n.create(nullTOP, 'c'); d = n.create(nullTOP, 'd')\n` +
      `b.inputConnectors[0].connect(a); c.inputConnectors[0].connect(b); d.inputConnectors[0].connect(c)\n` +
      `a.nodeX, a.nodeY = 0, 0; b.nodeX, b.nodeY = 200, 0; c.nodeX, c.nodeY = 2000, 900; d.nodeX, d.nodeY = 50, 300\n` +
      `f = n.create(annotateCOMP, 'group'); f.name = 'group'\n` +
      `f.par.Mode = 'annotate'; f.par.Titletext = 'Group'\n` +
      `f.nodeX, f.nodeY, f.nodeWidth, f.nodeHeight = -50, -50, 450, 200`);
    await td.waitFrames(2);
    assert.deepEqual((await frames(net))[0].encloses, ["a", "b"]);
    const reply = await call("td_arrange", { path: net });
    assert.equal(reply.annotations, 1);
    const [f] = await frames(net);
    assert.deepEqual(f.encloses, ["a", "b"], "a and b still inside, c and d still outside");
    assert.deepEqual(overlaps(await hostsOf(net)), []);
    for (const h of (await hostsOf(net)).filter((h) => h.name === "c" || h.name === "d")) {
      assert.ok(h.x + h.w <= f.x || f.x + f.w <= h.x || h.y + h.h <= f.y || f.y + f.h <= h.y, `${h.name} is clear of the frame`);
    }
  });

  test("framing operators that are spread out gathers them, and td_arrange keeps what td_build framed", async () => {
    const net = await fresh("b15");
    await call("td_build", { parent: net, ops: [
      { name: "a", type: "noiseTOP" }, { name: "b", type: "levelTOP", inputs: ["a"] },
      { name: "x", type: "noiseTOP" }, { name: "y", type: "nullTOP", inputs: ["x"] },
    ] });
    // Spread a and b out with x and y between them, as a network grows
    await td.exec(`n = op('${net}')\nn.op('a').nodeX, n.op('a').nodeY = 0, 0\nn.op('b').nodeX, n.op('b').nodeY = 900, 0\n` +
      `n.op('x').nodeX, n.op('x').nodeY = 300, 0\nn.op('y').nodeX, n.op('y').nodeY = 600, 0`);
    // No "ops": only framing what exists
    const reply = await call("td_build", { parent: net, annotate: [{ title: "Pair", ops: ["a", "b"] }] });
    assert.deepEqual(reply.gathered, ["annot_pair"]);
    assert.equal(reply.arranged, 4, "the whole network is laid out again");
    let [f] = await frames(net);
    assert.deepEqual(f.encloses, ["a", "b"]);
    for (const h of (await hostsOf(net)).filter((h) => h.name === "x" || h.name === "y")) {
      assert.ok(h.x + h.w <= f.x || f.x + f.w <= h.x || h.y + h.h <= f.y || f.y + f.h <= h.y, `${h.name} is outside`);
    }

    // Stretch the frame over x and y: td_arrange still groups only what td_build framed
    await td.exec(`f = op('${net}/annot_pair')\nf.nodeX, f.nodeY, f.nodeWidth, f.nodeHeight = -500, -500, 3000, 1200`);
    await call("td_arrange", { path: net });
    [f] = await frames(net);
    assert.deepEqual(f.encloses, ["a", "b"]);
    assert.deepEqual(overlaps(await hostsOf(net)), []);
  });

  /** Python: a constant TOP and 5 stages of level, level, null TOPs chained from it, in one row. */
  const chain = (net: string) =>
    `n = op('${net}')\nprev = n.create(constantTOP, 'src')\n` +
    `prev.par.colorr, prev.par.colorg, prev.par.colorb, prev.par.resolutionw, prev.par.resolutionh = 0.25, 0.5, 0.75, 64, 64\n` +
    `row = [prev]\nfor k in range(5):\n` +
    `    for name, kind in (('a%d' % k, levelTOP), ('b%d' % k, levelTOP), ('c%d' % k, nullTOP)):\n` +
    `        o = n.create(kind, name); o.inputConnectors[0].connect(prev); prev = o; row.append(o)\n` +
    `for i, o in enumerate(row):\n    o.nodeX, o.nodeY = i * 230, 0\n`;
  const stages = [0, 1, 2, 3, 4].map((k) => ({ title: `Stage ${k}`, ops: [...(k ? [] : ["src"]), `a${k}`, `b${k}`, `c${k}`] }));
  const pixelOf = (net: string) => `(lambda o: (o.cook(force=True), [round(v, 4) for v in o.sample(x=1, y=1)])[1])(op('${net}/c4'))`;
  /** Width over height of everything in a network. */
  const shape = async (net: string) => {
    const bs = await boxes(net);
    const w = Math.max(...bs.map((b) => b.x + b.w)) - Math.min(...bs.map((b) => b.x));
    const h = Math.max(...bs.map((b) => b.y + b.h)) - Math.min(...bs.map((b) => b.y));
    return w / h;
  };
  /** Each Select names its source, feeds something, and sits in the annotation it feeds, on its list. */
  const checkSelects = async (net: string, names: string[]) => {
    for (const s of names) {
      const info = await td.eval<{ source: string; feeds: string[]; framed: boolean }>(
        `(lambda s: {'source': s.par.top.eval().name, 'feeds': [c.owner.name for c in s.outputConnectors[0].connections],
          'framed': any(s in a.enclosedOPs and s.name in a.fetch('acromcp_framed', [s.name], search=False)
                        for a in s.parent().children if a.OPType == 'annotateCOMP')})(op('${net}/${s}'))`);
      assert.match(info.source, /^(c\d|src)$/, `${s} names its source`);
      assert.ok(info.feeds.length > 0, `${s} feeds something`);
      assert.ok(info.framed, `${s} is in the receiving annotation, and on its list`);
    }
  };

  test("td_arrange wraps a long chain of annotations into rows with Selects, in one undo step", async () => {
    const net = await fresh("b16");
    // A row of stages, each in an annotation made in the editor's way (no stored list)
    await td.exec(chain(net) +
      `for k in range(5):\n    ms = [n.op(x) for x in (['src'] if k == 0 else []) + ['a%d' % k, 'b%d' % k, 'c%d' % k]]\n` +
      `    f = n.create(annotateCOMP, 'stage%d' % k); f.name = 'stage%d' % k\n` +
      `    f.par.Mode = 'annotate'; f.par.Titletext = 'Stage %d' % k\n` +
      `    x0 = min(m.nodeX for m in ms) - 20; x1 = max(m.nodeX + m.nodeWidth for m in ms) + 20\n` +
      `    f.nodeX, f.nodeY, f.nodeWidth, f.nodeHeight = x0, -20, x1 - x0, max(m.nodeHeight for m in ms) + 80\n`);
    await td.waitFrames(2);
    const pixel = pixelOf(net);
    const before = await td.eval<number[]>(pixel);

    const plain = await call("td_arrange", { path: net, selects: false });
    assert.ok(plain.size[0] > 2 * plain.size[1], JSON.stringify(plain.size));
    assert.match(plain.hint, /"selects": false/);
    assert.equal(plain.selects, undefined);

    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const reply = await call("td_arrange", { path: net });
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);
    assert.ok(reply.selects.length > 0);
    assert.ok(reply.size[0] <= 2 * reply.size[1], JSON.stringify(reply.size));
    await checkSelects(net, reply.selects);
    // Every wire left runs forward, and the picture is the same
    const hosts = await hostsOf(net);
    const at = Object.fromEntries(hosts.map((h) => [h.name, h]));
    for (const h of hosts) for (const i of h.inputs) {
      assert.ok(at[i].x + at[i].w <= h.x, `${i} -> ${h.name} runs back`);
    }
    assert.deepEqual(overlaps(hosts), []);
    await td.waitFrames(2);  // the new Selects cook before the picture is read back
    assert.deepEqual(await td.eval<number[]>(pixel), before);

    await td.exec(`run("ui.undo.undo()", delayRef=op('/ui'), delayFrames=2)`);
    await td.waitFrames(4);
    assert.equal(await td.eval<number>(`len([c for c in op('${net}').children if c.name.startswith('select_')])`), 0);
    assert.equal(await td.eval<string>(`op('${net}/a1').inputs[0].name`), "c0", "the wire is back");
  });

  test("annotating a network arranged first lays it out again in rows, and a re-run keeps the Selects", async () => {
    const net = await fresh("b18");
    await td.exec(chain(net));
    await call("td_arrange", { path: net });
    const pixel = pixelOf(net);
    const before = await td.eval<number[]>(pixel);
    assert.ok(await shape(net) > 4, "one long row");

    const depth = await td.eval<number>("len(ui.undo.undoStack)");
    const reply = await call("td_build", { parent: net, annotate: stages });
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), depth + 1);
    assert.ok(reply.selects?.length > 0, JSON.stringify(reply));
    assert.equal(reply.arranged, 16 + reply.selects.length, "everything, the new Selects too");
    assert.ok(await shape(net) <= 2.2, `${await shape(net)}:1`);
    await checkSelects(net, reply.selects);
    for (const f of await frames(net)) {
      const k = f.title.slice(-1);
      for (const n of [`a${k}`, `b${k}`, `c${k}`]) assert.ok(f.encloses.includes(n), `${n} inside ${f.title}`);
    }
    const hosts = await hostsOf(net);
    const at = Object.fromEntries(hosts.map((h) => [h.name, h]));
    for (const h of hosts) for (const i of h.inputs) assert.ok(at[i].x + at[i].w <= h.x, `${i} -> ${h.name} runs back`);
    assert.deepEqual(overlaps(hosts), []);
    await td.waitFrames(2);
    assert.deepEqual(await td.eval<number[]>(pixel), before);

    // Building it all again with the same inputs leaves each Select standing in for its wire
    const count = await td.eval<number>(`len(op('${net}').children)`);
    const ops: Array<Record<string, unknown>> = [{ name: "src", type: "constantTOP" }];
    for (let k = 0; k < 5; k++) {
      ops.push({ name: `a${k}`, type: "levelTOP", inputs: [k ? `c${k - 1}` : "src"] },
        { name: `b${k}`, type: "levelTOP", inputs: [`a${k}`] }, { name: `c${k}`, type: "nullTOP", inputs: [`b${k}`] });
    }
    const again = await call("td_build", { parent: net, ops, annotate: stages });
    assert.equal(again.selects, undefined, JSON.stringify(again));
    assert.equal(await td.eval<number>(`len(op('${net}').children)`), count, "nothing added");
    for (const s of reply.selects as string[]) {
      assert.ok(await td.eval<boolean>(`len(op('${net}/${s}').outputConnectors[0].connections) > 0`), `${s} still feeds`);
    }
  });

  test("annotations take a colour by name, and new ones without one differ", async () => {
    const net = await fresh("b17");
    await call("td_build", { parent: net, ops: [1, 2, 3].map((i) => ({ name: `n${i}`, type: "noiseTOP" })), annotate: [
      { title: "A", color: "teal", ops: ["n1"] }, { title: "B", ops: ["n2"] }, { title: "C", ops: ["n3"] },
    ] });
    const colors = await td.eval<Record<string, number[]>>(
      `{a.par.Titletext.eval(): [round(a.par.Backcolorr.eval(), 2), round(a.par.Backcolorg.eval(), 2), round(a.par.Backcolorb.eval(), 2)]
        for a in op('${net}').children if a.OPType == 'annotateCOMP'}`);
    assert.deepEqual(colors.A, [0.17, 0.34, 0.34]);
    const all = Object.values(colors).map((c) => c.join());
    assert.equal(new Set(all).size, 3, JSON.stringify(colors));
    assert.ok(!all.includes("1,0,0"), "none keeps TD's script default red");
    const bad = await mcp.call("td_build", { parent: net, annotate: [{ title: "D", color: "pink", ops: ["n1"] }] });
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
