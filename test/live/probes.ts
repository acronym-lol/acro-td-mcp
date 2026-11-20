/**
 * Phase 0 probes: questions about TouchDesigner the rework's design depends on,
 * answered against the isolated test TD. Prints a markdown report to paste into
 * test/live/PROBES.md.
 *
 *   ACRO_TD_LIVE=1 node test/live/probes.ts
 *
 * Not run: creating and destroying an operator in the same frame (it may crash
 * TD). Try that by hand in a throwaway TouchDesigner.
 */

import { liveGuard } from "./lib/guard.ts";
import { resetSandbox, removeSandbox, SANDBOX } from "./lib/sandbox.ts";
import type { TD } from "./lib/td.ts";

const guard = await liveGuard();
if (!guard.ok) {
  console.error(`Not probing: ${guard.reason}`);
  process.exit(1);
}
const td: TD = guard.td;
const out: string[] = [];
const say = (line: string) => { out.push(line); console.log(line); };

async function undoStack(): Promise<string[]> {
  return td.eval<string[]>("list(ui.undo.undoStack)");
}

/** Entries added between two reads of the stack, whichever end TD adds them at. */
let newestFirst = false;
function added(before: string[], after: string[]): string[] {
  const n = after.length - before.length;
  if (n <= 0) return [];
  return newestFirst ? after.slice(0, n) : after.slice(-n);
}

/** Run statements, then wait two frames so deferred runs and cooks settle. */
async function step(code: string, frames = 2) {
  await td.exec(code);
  await td.waitFrames(frames);
}

await resetSandbox(td);
try {
  say(`# AcroMCP probes`);
  say("");
  say(`- TouchDesigner ${await td.eval<string>("app.version + '.' + app.build")}, Python ${await td.eval<string>("__import__('sys').version.split()[0]")}`);
  say(`- undo enabled: state=${await td.eval("ui.undo.state")}, globalState=${await td.eval("ui.undo.globalState")}`);

  // --- Undo ------------------------------------------------------------------
  say("");
  say("## Undo");
  say(`- Inside a deferred run(): ui.undo.state=${await (async () => {
    await td.exec("run(\"op('/').store('probe_undo_state', ui.undo.state)\", delayFrames=1)");
    await td.waitFrames(3);
    const v = await td.eval("op('/').fetch('probe_undo_state', None)");
    await td.exec("op('/').unstore('probe_undo_state')");
    return v;
  })()}`);

  // Which end of undoStack is newest? Add one named block and look for it.
  let before = await undoStack();
  await step(`ui.undo.startBlock('probe order')\nop('${SANDBOX}').create(nullTOP, 'order_probe')\nui.undo.endBlock()`);
  let after = await undoStack();
  newestFirst = after[0] === "probe order";
  say(`- undoStack lists the newest entry ${newestFirst ? "first" : "last"} (${after.length} entries; first ${JSON.stringify(after[0])}, last ${JSON.stringify(after.at(-1))})`);

  before = await undoStack();
  await step(`op('${SANDBOX}').create(noiseTOP, 'no_block')`);
  after = await undoStack();
  say(`- A script change with no block adds ${after.length - before.length} undo entries ${JSON.stringify(added(before, after))}`);

  before = await undoStack();
  await step("ui.undo.startBlock('probe empty')\nui.undo.endBlock()");
  after = await undoStack();
  say(`- An empty block adds ${after.length - before.length} entries`);

  before = await undoStack();
  await step(
    "ui.undo.startBlock('probe one')\n" +
    `op('${SANDBOX}').create(noiseTOP, 'in_block_a')\n` +
    `op('${SANDBOX}').create(levelTOP, 'in_block_b')\n` +
    "ui.undo.endBlock()");
  after = await undoStack();
  say(`- A block with two creates adds ${after.length - before.length} entries ${JSON.stringify(added(before, after))}`);

  before = await undoStack();
  await step(
    "ui.undo.startBlock('probe par')\n" +
    `op('${SANDBOX}/in_block_a').par.period = 7\n` +
    "ui.undo.endBlock()");
  after = await undoStack();
  say(`- A block with one parameter change adds ${after.length - before.length} entries ${JSON.stringify(added(before, after))}`);

  before = await undoStack();
  await step(
    "ui.undo.startBlock('probe outer')\n" +
    `op('${SANDBOX}').create(noiseTOP, 'outer_a')\n` +
    "ui.undo.startBlock('probe inner')\n" +
    `op('${SANDBOX}').create(noiseTOP, 'inner_b')\n` +
    "ui.undo.endBlock()\n" +
    "ui.undo.endBlock()");
  after = await undoStack();
  say(`- Nested blocks add ${after.length - before.length} entries ${JSON.stringify(added(before, after))}`);

  before = await undoStack();
  await step(
    "ui.undo.startBlock('probe deferred')\n" +
    `run("op('${SANDBOX}').create(noiseTOP, 'deferred_c')", delayFrames=1)\n` +
    "ui.undo.endBlock()", 4);
  after = await undoStack();
  say(`- A change deferred with run() from inside a block adds ${after.length - before.length} entries ${JSON.stringify(added(before, after))}`);

  before = await undoStack();
  await step(
    "try:\n" +
    "    ui.undo.startBlock('probe raise')\n" +
    `    op('${SANDBOX}').create(noiseTOP, 'before_raise')\n` +
    "    raise RuntimeError('probe')\n" +
    "except RuntimeError:\n" +
    "    pass\n" +
    "finally:\n" +
    "    ui.undo.endBlock()");
  after = await undoStack();
  say(`- A block closed in finally after an exception adds ${after.length - before.length} entries ${JSON.stringify(added(before, after))}`);

  // Undo the 'probe one' style block from a later frame: does one undo remove both ops?
  await step(
    "ui.undo.startBlock('probe revert')\n" +
    `op('${SANDBOX}').create(noiseTOP, 'revert_a')\n` +
    `op('${SANDBOX}').create(noiseTOP, 'revert_b')\n` +
    "ui.undo.endBlock()");
  await step(`run("ui.undo.undo()", delayFrames=1)`, 3);
  const reverted = await td.eval<boolean[]>(`[op('${SANDBOX}/revert_a') is None, op('${SANDBOX}/revert_b') is None]`);
  say(`- One deferred ui.undo.undo() removed revert_a: ${reverted[0]}, revert_b: ${reverted[1]}`);
  await step(`run("ui.undo.redo()", delayFrames=1)`, 3);
  const redone = await td.eval<boolean[]>(`[op('${SANDBOX}/revert_a') is not None, op('${SANDBOX}/revert_b') is not None]`);
  say(`- ui.undo.redo() brought back revert_a: ${redone[0]}, revert_b: ${redone[1]}`);

  before = await undoStack();
  await step(
    "ui.undo.startBlock('probe disabled', enable=False)\n" +
    `op('${SANDBOX}').create(noiseTOP, 'not_recorded')\n` +
    "ui.undo.endBlock()");
  after = await undoStack();
  say(`- A block started with enable=False adds ${after.length - before.length} entries`);

  // --- Errors ---------------------------------------------------------------
  say("");
  say("## Errors");
  const errorsOf = (path: string) => td.eval<Record<string, string>>(
    `{'errors': op('${path}').errors(), 'warnings': op('${path}').warnings(), 'scriptErrors': op('${path}').scriptErrors()}`);

  // A Text DAT run() from a later frame, so nothing in this request catches it.
  await step(
    `d = op('${SANDBOX}').create(textDAT, 'bad_script')\n` +
    "d.text = 'raise ValueError(\"probe script error\")'\n" +
    `run("op('${SANDBOX}/bad_script').run()", delayFrames=1)`, 4);
  say(`- A Text DAT whose run() raises: ${JSON.stringify(await errorsOf(`${SANDBOX}/bad_script`))}`);

  // A DAT Execute callback that raises when its table changes (trial T07's case).
  await step(
    `t = op('${SANDBOX}').create(tableDAT, 'watched')\n` +
    `x = op('${SANDBOX}').create(datexecuteDAT, 'bad_callback')\n` +
    "x.par.dat = t.name\n" +
    "x.par.tablechange = True\n" +
    "x.text = 'def onTableChange(dat):\\n    raise ValueError(\"probe callback error\")\\n    return\\n'", 2);
  await step(`op('${SANDBOX}/watched').appendRow(['probe'])`, 4);
  say(`- A DAT Execute callback that raises: ${JSON.stringify(await errorsOf(`${SANDBOX}/bad_callback`))}`);
  say(`- Its parent with recurse=True: scriptErrors = ${JSON.stringify(await td.eval(`op('${SANDBOX}').scriptErrors(recurse=True)`))}, errors = ${JSON.stringify(await td.eval(`op('${SANDBOX}').errors(recurse=True)`))}`);

  await step(
    `g = op('${SANDBOX}').create(glslTOP, 'bad_glsl')\n` +
    "g.viewer = True", 3);
  const docks = await td.eval<string[]>(`[d.name for d in op('${SANDBOX}/bad_glsl').docked]`);
  say(`- A new GLSL TOP docks: ${JSON.stringify(docks)}`);
  await step(
    `px = op(op('${SANDBOX}/bad_glsl').par.pixeldat.eval())\n` +
    "px.text = 'out vec4 fragColor;\\nvoid main() { fragColor = vec4(1.0) + undefinedThing; }'\n" +
    `op('${SANDBOX}/bad_glsl').cook(force=True)`, 4);
  say(`- A failing GLSL TOP: ${JSON.stringify(await errorsOf(`${SANDBOX}/bad_glsl`))}`);
  const info = await td.eval<string | null>(`op('${SANDBOX}/bad_glsl_info').text if op('${SANDBOX}/bad_glsl_info') else None`);
  say(`- Its _info DAT says:`);
  say("```");
  say((info ?? "(no _info DAT)").trim());
  say("```");

  // --- Web Server DAT --------------------------------------------------------
  say("");
  say("## Web Server DAT");
  say(`- localaddress parameter: ${await td.eval("hasattr(op('/AcroMCP/webserver').par, 'localaddress')")}`);
  say(`- The extension's core module: ${await td.eval("repr(type(op('/AcroMCP').ext.AcroMCP).__init__.__globals__.get('core'))")}`);
} finally {
  await removeSandbox(td);
}
