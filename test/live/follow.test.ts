// Follow: a write pans the first network editor to what it made or changed.
// The raw-HTTP helper (td.exec) goes through the same route, so each test parks the
// pane somewhere else with a plain exec that makes nothing, then makes the MCP call.
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

const PANE = "[p for p in ui.panes if p.type == PaneType.NETWORKEDITOR][0]";
const NET = `${SANDBOX}/net`;
// Follow shows a write two frames later, and a pan into another network two more after that
const SETTLE = 8;

interface View { owner: string; inView: boolean; current: boolean; zoomOk: boolean }

/** Whether `path` sits inside the pane's visible area, left of the parameter panel, at a zoom of 1 or less. */
async function view(td: TD, path: string): Promise<View> {
  return td.call<View>(`
PANEL = 400
def view(path):
    p = ${PANE}
    o = op(path)
    bl, tr = p.bottomLeft, p.topRight
    panel = PANEL if p.showParameters else 0
    cx = p.x - panel / 2.0 / p.zoom
    half_w = (tr.x - bl.x - panel) / 2.0 / p.zoom
    half_h = (tr.y - bl.y) / 2.0 / p.zoom
    inside = abs(o.nodeCenterX - cx) <= half_w and abs(o.nodeCenterY - p.y) <= half_h
    return {'owner': p.owner.path, 'inView': bool(inside), 'current': bool(o.current), 'zoomOk': p.zoom <= 1.0001}
`, `view(${JSON.stringify(path)})`);
}

/**
 * Point the pane at / with the sandbox far out of view. Makes nothing, so Follow stays still.
 * Waits first, so a Follow still on its way from an earlier setup exec can't land afterwards.
 */
async function park(td: TD, owner = "/"): Promise<void> {
  await td.waitFrames(SETTLE);
  await td.exec(`p = ${PANE}\np.owner = op(${JSON.stringify(owner)})`);
  await td.waitFrames(2);
  await td.exec(`p = ${PANE}\np.x, p.y = -50000, -50000`);
  await td.waitFrames(2);
}

async function paneXY(td: TD): Promise<[number, number]> {
  return td.eval(`(lambda p: (p.x, p.y))(${PANE})`);
}

describe("live: follow", { skip }, () => {
  let td: TD;
  let mcp: McpSession;
  let saved: [string, number, number, number];
  let savedTime: number;

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    saved = await td.eval(`(lambda p: (p.owner.path, p.x, p.y, p.zoom))(${PANE})`);
    // The glide tests come last; until then, jump, so each test checks where Follow lands
    savedTime = await td.eval("op('/AcroMCP').par.Followtime.eval()");
    await td.exec("op('/AcroMCP').par.Followtime = 0");
    await resetSandbox(td);
    await td.exec(`n = op('${SANDBOX}').create(baseCOMP, 'net')\nn.nodeX, n.nodeY = 0, 0`);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await td.exec(`op('/AcroMCP').par.Follow = True\nop('/AcroMCP').par.Followtime = ${savedTime}`);
    const [owner, x, y, zoom] = saved;
    await td.exec(`p = ${PANE}\np.owner = op(${JSON.stringify(owner)})\np.x, p.y, p.zoom = ${x}, ${y}, ${zoom}`);
    await removeSandbox(td);
  });

  test("Follow is on by default", async () => {
    assert.equal(await td.eval("op('/AcroMCP').par.Follow.default"), true);
  });

  test("td_execute that makes an operator shows it, and adds nothing", async () => {
    await park(td);
    const reply = await mcp.call("td_execute", {
      code: `o = op('${NET}').create(nullTOP, 'far1')\no.nodeX, o.nodeY = 6000, 4000`,
    });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.deepEqual(await view(td, `${NET}/far1`), { owner: NET, inView: true, current: true, zoomOk: true });
    assert.equal(await td.eval(`len(op('${NET}').children)`), 1);
  });

  test("a pane already in the network at a close-up zoom zooms out to show new work", async () => {
    // What the T11 run hit: the pane stayed on a COMP remade at the same path, at its fresh ~11x zoom
    await td.exec(`p = ${PANE}\np.owner = op('${NET}')`);
    await td.waitFrames(2);
    await td.exec(`p = ${PANE}\np.zoom = 11.0\np.x, p.y = 0, 0`);
    await td.waitFrames(2);
    const reply = await mcp.call("td_execute", {
      code: `o = op('${NET}').create(nullTOP, 'far4')\no.nodeX, o.nodeY = 1500, 800`,
    });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.deepEqual(await view(td, `${NET}/far4`), { owner: NET, inView: true, current: true, zoomOk: true });
  });

  test("td_set_par shows the operator it changed", async () => {
    await td.exec(`o = op('${NET}').create(constantTOP, 'far2')\no.nodeX, o.nodeY = -7000, -3000`);
    await park(td);
    const reply = await mcp.call("td_set_par", { path: `${NET}/far2`, pars: { colorr: 0.5 } });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.deepEqual(await view(td, `${NET}/far2`), { owner: NET, inView: true, current: true, zoomOk: true });
  });

  test("the pane is still untouched the frame after the write", async () => {
    // Embody had TD hang on editor changes made in the write's own frame (their issue #57)
    await park(td);
    const reply = await mcp.call("td_execute", {
      code:
        `o = op('${NET}').create(nullTOP, 'far5')\no.nodeX, o.nodeY = -3000, 5000\n` +
        `run("op('${SANDBOX}').store('owner_next_frame', ${PANE}.owner.path)", delayRef=op('/ui'), delayFrames=2)`,
    });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.equal(await td.eval(`op('${SANDBOX}').fetch('owner_next_frame', None)`), "/");
    assert.deepEqual(await view(td, `${NET}/far5`), { owner: NET, inView: true, current: true, zoomOk: true });
  });

  test("it still follows into another network while the timeline is paused", async () => {
    const playing = await td.eval<boolean>("root.time.play");
    await td.exec("root.time.play = False");
    try {
      await park(td);
      const reply = await mcp.call("td_execute", {
        code: `o = op('${NET}').create(nullTOP, 'far6')\no.nodeX, o.nodeY = 4000, -6000`,
      });
      assert.equal(reply.isError, false, reply.text);
      await td.waitFrames(SETTLE);
      assert.deepEqual(await view(td, `${NET}/far6`), { owner: NET, inView: true, current: true, zoomOk: true });
    } finally {
      await td.exec(`root.time.play = ${playing ? "True" : "False"}`);
    }
  });

  test("a read moves nothing", async () => {
    await park(td);
    const reply = await mcp.call("td_execute", { code: `op('${NET}/far1').nodeX` });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.equal((await view(td, `${NET}/far1`)).owner, "/");
  });

  test("with Follow off, the pane stays put", async () => {
    await td.exec(`op('/AcroMCP').par.Follow = False`);
    await park(td);
    const reply = await mcp.call("td_execute", { code: `op('${NET}').create(nullTOP, 'far3')` });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.equal((await view(td, `${NET}/far3`)).owner, "/");
    await td.exec(`op('/AcroMCP').par.Follow = True`);
  });

  test("Follow Time defaults to half a second", async () => {
    assert.equal(await td.eval("op('/AcroMCP').par.Followtime.default"), 0.5);
  });

  test("in the same network, it glides there over Follow Time", async () => {
    await td.exec("op('/AcroMCP').par.Followtime = 0.5");
    await park(td, NET);
    const reply = await mcp.call("td_execute", {
      code: `o = op('${NET}').create(nullTOP, 'glide1')\no.nodeX, o.nodeY = 6000, 4000`,
    });
    assert.equal(reply.isError, false, reply.text);
    // A 30-frame glide that starts two frames after the write: partway after 8 frames
    await td.waitFrames(8);
    const [x, y] = await paneXY(td);
    assert.ok(x > -45000 && x < 0 && y > -45000 && y < 0, `partway from -50000 to the work: ${x}, ${y}`);
    await td.waitFrames(40);
    assert.deepEqual(await view(td, `${NET}/glide1`), { owner: NET, inView: true, current: true, zoomOk: true },
      `pane at ${await td.eval(`(lambda p: (round(p.x), round(p.y), round(p.zoom, 3)))(${PANE})`)}`);
  });

  test("a glide stops when you move the view yourself", async () => {
    await td.exec("op('/AcroMCP').par.Followtime = 1");
    await park(td, NET);
    const reply = await mcp.call("td_execute", {
      code: `o = op('${NET}').create(nullTOP, 'glide2')\no.nodeX, o.nodeY = -6000, 7000`,
    });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(6);
    const [gx, gy] = await paneXY(td);
    assert.ok(gx > -49000 && gx < -6000 && gy > -49000 && gy < 7000, `still gliding when moved: ${gx}, ${gy}`);
    await td.exec(`p = ${PANE}\np.x, p.y = 12345, 678`);
    await td.waitFrames(70);
    const [x, y] = await paneXY(td);
    assert.ok(Math.abs(x - 12345) < 0.01 && Math.abs(y - 678) < 0.01, `left where it was put: ${x}, ${y}`);
  });

  test("work in another network is still a cut, not a glide", async () => {
    await td.exec("op('/AcroMCP').par.Followtime = 0.5");
    await park(td);
    const reply = await mcp.call("td_execute", {
      code: `o = op('${NET}').create(nullTOP, 'glide3')\no.nodeX, o.nodeY = 3000, -4000`,
    });
    assert.equal(reply.isError, false, reply.text);
    await td.waitFrames(SETTLE);
    assert.deepEqual(await view(td, `${NET}/glide3`), { owner: NET, inView: true, current: true, zoomOk: true });
  });
});
