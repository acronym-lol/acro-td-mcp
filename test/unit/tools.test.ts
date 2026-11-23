// What the model sees at connect: the tool list and the instructions.
// The snapshot catches unintended schema drift (SDK or zod upgrades included);
// the budget keeps the per-session context cost from creeping up.
//
// After an intended change: UPDATE_SNAPSHOTS=1 npm test, then review the diff.
// The budget counts what the model reads (see modelBytes) and only moves down by hand, in
// snapshots/budget.json. Phase 0 was 7909 bytes.
import { test, describe, before, after } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { startHarness, type Harness } from "./helpers/harness.ts";
import { modelBytes } from "./helpers/model-bytes.ts";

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
    // What the model reads: instructions, and each tool's name, description and input schema.
    // Titles, annotations and the SDK's $schema/execution fields go to the client, not the model.
    const file = resolve(snapshotDir, "budget.json");
    const bytes = modelBytes(instructions, tools);
    if (!existsSync(file)) {
      mkdirSync(snapshotDir, { recursive: true });
      writeFileSync(file, JSON.stringify({ modelBytes: bytes }, null, 2) + "\n");
      return;
    }
    const budget = JSON.parse(readFileSync(file, "utf-8")) as { modelBytes: number };
    assert.ok(bytes <= budget.modelBytes,
      `the model reads ${bytes} bytes of instructions and tools, over the ${budget.modelBytes}-byte budget`);
  });

  test("every tool says whether it only reads", () => {
    for (const t of tools) {
      assert.equal(typeof t.annotations?.readOnlyHint, "boolean", `${t.name} has no readOnlyHint`);
    }
  });

  test("tools that change TouchDesigner say so", () => {
    const writes = tools.filter((t) => t.annotations?.readOnlyHint === false).map((t) => t.name).sort();
    assert.deepEqual(writes, ["td_arrange", "td_build", "td_dat", "td_execute", "td_panel_click", "td_set_par"]);
  });

  test("the instructions point at the guide and stay short", () => {
    assert.match(instructions, /td_guide/);
    assert.ok(Buffer.byteLength(instructions) < 1200, `instructions are ${Buffer.byteLength(instructions)} bytes`);
  });
});
