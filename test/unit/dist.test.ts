// The committed bundle is what users run (.mcp.json points at dist/index.js).
// Start it over real stdio and check it lists the same tools as the source.
// It never calls a tool, so it never talks to a TouchDesigner.
import { test } from "node:test";
import assert from "node:assert/strict";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { startHarness } from "./helpers/harness.ts";

const moduleDir = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");

test("dist/index.js starts on stdio and lists the same tools as src", async () => {
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [resolve(moduleDir, "dist", "index.js")],
    // Pin an unused port so nothing could ever reach a real TD
    env: { ...process.env, ACRO_TD_MCP_PORT: "1" } as Record<string, string>,
    stderr: "pipe",
  });
  const client = new Client({ name: "dist-smoke", version: "0.0.0" });
  await client.connect(transport);
  try {
    const fromDist = (await client.listTools()).tools.map((t) => t.name).sort();

    const h = await startHarness();
    const fromSrc = (await h.mcp.listTools()).tools.map((t) => t.name).sort();
    await h.close();

    assert.deepEqual(fromDist, fromSrc, "dist/ is stale: run npm run build");
  } finally {
    await client.close();
  }
});
