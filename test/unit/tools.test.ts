// What the model sees at connect: the tool list and the instructions.
// The snapshot catches unintended schema drift (SDK or zod upgrades included);
// the budget keeps the per-session context cost from creeping up.
//
// After an intended change: UPDATE_SNAPSHOTS=1 npm test, then review the diff.
// The budget only moves down by hand, in snapshots/budget.json.
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { startHarness, type Harness } from "./helpers/harness.ts";

const snapshotDir = resolve(dirname(fileURLToPath(import.meta.url)), "snapshots");
const update = process.env.UPDATE_SNAPSHOTS === "1";

describe("tools/list", () => {
  let h: Harness;
  let tools: Awaited<ReturnType<Harness["mcp"]["listTools"]>>["tools"];
  let instructions = "";

  before(async () => {
    h = await startHarness();
    tools = (await h.mcp.listTools()).tools;
    instructions = h.mcp.getInstructions() ?? "";
  });
  after(async () => { await h.close(); });

  test("matches the snapshot", () => {
    const file = resolve(snapshotDir, "tools-list.json");
    const current = JSON.stringify({ instructions, tools }, null, 2) + "\n";
    if (update || !existsSync(file)) {
      mkdirSync(snapshotDir, { recursive: true });
      writeFileSync(file, current);
      return;
    }
    assert.equal(current, readFileSync(file, "utf-8"),
      "tools/list changed; if intended, run UPDATE_SNAPSHOTS=1 npm test and review the diff");
  });

  test("stays within the context budget", () => {
    const file = resolve(snapshotDir, "budget.json");
    const bytes = Buffer.byteLength(JSON.stringify({ instructions, tools }));
    if (!existsSync(file)) {
      mkdirSync(snapshotDir, { recursive: true });
      writeFileSync(file, JSON.stringify({ toolsListBytes: bytes }, null, 2) + "\n");
      return;
    }
    const { toolsListBytes } = JSON.parse(readFileSync(file, "utf-8")) as { toolsListBytes: number };
    assert.ok(bytes <= toolsListBytes,
      `tools/list + instructions is ${bytes} bytes, over the ${toolsListBytes}-byte budget`);
  });

  test("every tool says whether it only reads", () => {
    for (const t of tools) {
      assert.equal(typeof t.annotations?.readOnlyHint, "boolean", `${t.name} has no readOnlyHint`);
    }
  });

  test("tools that change TouchDesigner say so", () => {
    const writes = tools.filter((t) => t.annotations?.readOnlyHint === false).map((t) => t.name).sort();
    assert.deepEqual(writes, ["td_arrange", "td_build", "td_execute", "td_panel_click", "td_set_par"]);
  });

  test("the instructions point at the guide and stay short", () => {
    assert.match(instructions, /td_guide/);
    assert.ok(Buffer.byteLength(instructions) < 1200, `instructions are ${Buffer.byteLength(instructions)} bytes`);
  });
});
