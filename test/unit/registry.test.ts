import { test } from "node:test";
import assert from "node:assert/strict";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { normalizePath, pickInstance, readRegistry, type TDInstance } from "../../src/client.ts";

function inst(port: number, projectPath: string, pid = process.pid): TDInstance {
  return { port, project_name: `p${port}`, project_path: projectPath, pid, started: "" };
}

test("normalizePath uses forward slashes and lower case", () => {
  assert.equal(normalizePath("C:\\Software\\Acro-TD-Core"), "c:/software/acro-td-core");
});

test("pickInstance returns null when nothing is running", () => {
  assert.equal(pickInstance([], "C:/x"), null);
});

test("pickInstance prefers an exact match over a containing project", () => {
  const main = inst(54200, "C:/Software/acro-td-core");
  const worktree = inst(54201, "C:/Software/acro-td-core/.claude/worktrees/mcp-rework");
  assert.equal(pickInstance([main, worktree], "C:\\Software\\acro-td-core\\.claude\\worktrees\\mcp-rework"), worktree);
});

test("pickInstance finds the project that contains the working directory", () => {
  const a = inst(54200, "C:/Projects/A");
  const b = inst(54201, "C:/Projects/B");
  assert.equal(pickInstance([a, b], "C:/Projects/B/scripts"), b);
});

test("pickInstance finds a project inside the working directory", () => {
  const a = inst(54200, "C:/Projects/A");
  assert.equal(pickInstance([a], "C:/Projects"), a);
});

test("pickInstance falls back to the first instance", () => {
  const a = inst(54200, "C:/Projects/A");
  const b = inst(54201, "C:/Projects/B");
  assert.equal(pickInstance([a, b], "D:/elsewhere"), a);
});

test("pickInstance prefers the deepest project that contains the working directory",
  { todo: "Phase 1: today the first registered containing project wins, so a subfolder of a worktree picks the main checkout's TD" },
  () => {
    const main = inst(54200, "C:/Software/acro-td-core");
    const worktree = inst(54201, "C:/Software/acro-td-core/.claude/worktrees/mcp-rework");
    assert.equal(pickInstance([main, worktree], "C:/Software/acro-td-core/.claude/worktrees/mcp-rework/modules/acro-td-mcp"), worktree);
  });

test("readRegistry handles a missing file, bad JSON and dead processes", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "acro-registry-"));
  try {
    const file = path.join(dir, "acro-td-mcp-instances.json");
    assert.deepEqual(readRegistry(file), []);

    fs.writeFileSync(file, "{ not json");
    assert.deepEqual(readRegistry(file), []);

    const alive = inst(54200, "C:/A", process.pid);
    const dead = inst(54201, "C:/B", 2147483646);
    fs.writeFileSync(file, JSON.stringify({ instances: [alive, dead] }));
    assert.deepEqual(readRegistry(file), [alive]);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
