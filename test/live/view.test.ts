// td_view and td_values against the test TouchDesigner. Image sizes are read from the
// JPEG or PNG header, never by comparing pixels.
// Skipped unless the guard in lib/guard.ts passes. Run: ACRO_TD_LIVE=1 npm run test:live
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { existsSync, statSync } from "node:fs";
import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, spawnServer, SANDBOX, type McpSession } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
const skip = guard.ok ? false : guard.reason;

/** Width and height from a PNG's IHDR or a JPEG's SOF marker. */
export function imageSize(b64: string): { kind: string; width: number; height: number } {
  const b = Buffer.from(b64, "base64");
  if (b.readUInt32BE(0) === 0x89504e47) return { kind: "png", width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
  assert.equal(b.readUInt16BE(0), 0xffd8, "not a PNG or JPEG");
  let i = 2;
  while (i < b.length) {
    const marker = b.readUInt16BE(i);
    const length = b.readUInt16BE(i + 2);
    if (marker >= 0xffc0 && marker <= 0xffc3) return { kind: "jpg", height: b.readUInt16BE(i + 5), width: b.readUInt16BE(i + 7) };
    i += 2 + length;
  }
  throw new Error("JPEG without a frame header");
}

describe("live: td_view and td_values", { skip }, () => {
  let td: TD;
  let mcp: McpSession;
  let follow: boolean;

  const view = async (args: Record<string, unknown>) => {
    const reply = await mcp.call("td_view", args);
    assert.equal(reply.isError, false, reply.text);
    const img = reply.content.find((c) => c.type === "image");
    return { about: JSON.parse(reply.text), img, size: img ? imageSize(img.data) : null };
  };
  const values = async (args: Record<string, unknown>) => {
    const reply = await mcp.call("td_values", args);
    assert.equal(reply.isError, false, reply.text);
    return JSON.parse(reply.text);
  };

  before(async () => {
    if (!guard.ok) return;
    td = guard.td;
    follow = await td.eval<boolean>("bool(op('/AcroMCP').par.Follow)");
    await td.exec("op('/AcroMCP').par.Follow = False");
    await resetSandbox(td);
    await td.exec(
      `b = op('${SANDBOX}')\n` +
      `n = b.create(noiseTOP, 'noise1')\nn.par.resolutionw, n.par.resolutionh = 1280, 720\n` +
      `c = b.create(constantTOP, 'colour')\nc.par.colorr, c.par.colorg, c.par.colorb = 0.25, 0.5, 0.75\n` +
      `k = b.create(constantTOP, 'black')\nk.par.colorr = k.par.colorg = k.par.colorb = 0\n` +
      `ch = b.create(constantCHOP, 'chan')\nch.par.name0, ch.par.value0 = 'level', 0.4\n` +
      `t = b.create(tableDAT, 'tab')\nt.appendRow(['x', 'y'])\n` +
      `f = b.create(feedbackTOP, 'fb')\nf.par.top = 'noise1'`
    );
    await td.waitFrames(3);
    mcp = await spawnServer(guard.port);
  });
  after(async () => {
    if (!guard.ok) return;
    await mcp?.close();
    await td.exec(`op('/AcroMCP').par.Follow = ${follow ? "True" : "False"}\nroot.time.play = True`);
    await removeSandbox(td);
  });

  test("a TOP comes back as a JPEG the size of its preset, aspect kept", async () => {
    for (const [size, w, h] of [["small", 256, 144], ["medium", 512, 288], ["large", 1024, 576]] as const) {
      const { about, size: got } = await view({ path: `${SANDBOX}/noise1`, size });
      assert.deepEqual(got, { kind: "jpg", width: w, height: h }, size);
      assert.deepEqual(about.image, [w, h]);
      assert.deepEqual(about.res, [1280, 720]);
      assert.equal(about.note, undefined);
    }
  });

  test("a small TOP isn't scaled up", async () => {
    const { size } = await view({ path: `${SANDBOX}/colour`, size: "large" });
    assert.deepEqual(size, { kind: "jpg", width: 256, height: 256 });
  });

  test("a medium image stays under 100 KB", async () => {
    const { img } = await view({ path: `${SANDBOX}/noise1` });
    assert.ok(Buffer.from(img!.data, "base64").length < 100_000);
  });

  test("a blank image says so", async () => {
    const { about } = await view({ path: `${SANDBOX}/black` });
    assert.equal(about.note, "The image is all black.");
    const flat = await view({ path: `${SANDBOX}/colour` });
    assert.match(flat.about.note, /one flat colour: rgb\(64, 12[78], 191\)/);
  });

  test("a table comes back as the viewer's PNG", async () => {
    const { about, size } = await view({ path: `${SANDBOX}/tab` });
    assert.equal(about.format, "png");
    assert.deepEqual(size, { kind: "png", width: 512, height: 288 });
    assert.equal(about.note, undefined, "the viewer drew nothing");
  });

  test("delay_frames works while the timeline is paused", async () => {
    await td.exec("root.time.play = False");
    try {
      const started = Date.now();
      const { size } = await view({ path: `${SANDBOX}/noise1`, delay_frames: 10, size: "small" });
      assert.equal(size!.width, 256);
      assert.ok(Date.now() - started < 5000);
    } finally {
      await td.exec("root.time.play = True");
    }
  });

  test("pulse runs before the capture, and a bad pulse is a failed call", async () => {
    const { size } = await view({ path: `${SANDBOX}/fb`, pulse: [`${SANDBOX}/fb.resetpulse`], size: "small" });
    assert.equal(size!.kind, "jpg");
    const bad = await mcp.call("td_view", { path: `${SANDBOX}/fb`, pulse: [`${SANDBOX}/fb.nosuchpulse`] });
    assert.equal(bad.isError, true);
    assert.match(bad.text, /no parameter "nosuchpulse"/);
  });

  test("save returns a file path instead of the image", async () => {
    const reply = await mcp.call("td_view", { path: `${SANDBOX}/noise1`, save: true });
    assert.equal(reply.isError, false, reply.text);
    assert.equal(reply.content.length, 1);
    const { file } = JSON.parse(reply.text);
    assert.ok(existsSync(file) && statSync(file).size > 1000, file);
  });

  test("viewing adds no undo steps and leaves AcroMCP's capture operators idle", async () => {
    const before = await td.eval<number>("len(ui.undo.undoStack)");
    await view({ path: `${SANDBOX}/noise1` });
    await view({ path: `${SANDBOX}/tab` });
    assert.equal(await td.eval<number>("len(ui.undo.undoStack)"), before);
    // Parameters, not width: nothing cooks them again until the next capture
    assert.deepEqual(await td.eval("(op('/AcroMCP/view_select').par.top.eval(), op('/AcroMCP/view_select').par.resolutionw.eval())"), [null, 4]);
    assert.deepEqual(await td.eval("(op('/AcroMCP/panel_opviewer').par.opviewer.eval(), op('/AcroMCP/panel_opviewer').par.resolutionw.eval())"), [null, 4]);
  });

  test("td_values measures a TOP: mean, range and a grid of cells", async () => {
    const v = await values({ path: `${SANDBOX}/colour`, grid: 2 });
    for (const [got, want] of [[v.mean.slice(0, 3), [0.25, 0.5, 0.75]], [v.min, [0.25, 0.5, 0.75]], [v.max, [0.25, 0.5, 0.75]]]) {
      got.forEach((x: number, i: number) => assert.ok(Math.abs(x - want[i]) < 0.01, `${x} vs ${want[i]}`));
    }
    assert.equal(v.grid.length, 2);
    assert.equal(v.grid[0].length, 2);
    assert.match(v.note, /one flat colour/);
  });

  test("td_values gives CHOP channel stats and a table's first rows", async () => {
    const chop = await values({ path: `${SANDBOX}/chan` });
    assert.deepEqual(chop.channels, [{ name: "level", min: 0.4, max: 0.4, mean: 0.4, last: 0.4 }]);
    const table = await values({ path: `${SANDBOX}/tab` });
    // A new Table DAT starts with one empty row
    assert.deepEqual(table.first_rows, [["", ""], ["x", "y"]]);
  });

  test("td_values compare_to measures the difference", async () => {
    const v = await values({ path: `${SANDBOX}/black`, compare_to: `${SANDBOX}/colour`, grid: 1 });
    assert.equal(v.compare_to, `${SANDBOX}/colour`);
    assert.ok(Math.abs(v.difference.max_abs - 0.75) < 0.01, JSON.stringify(v.difference));
    const wrong = await mcp.call("td_values", { path: `${SANDBOX}/black`, compare_to: `${SANDBOX}/chan` });
    assert.equal(wrong.isError, true);
    assert.match(wrong.text, /must be a TOP/);
  });
});
