/**
 * A /mcp_test COMP that live tests build inside, far from the rest of the
 * project, plus helpers to spawn the built MCP server against the test TD.
 */

import { resolve } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import type { TD } from "./td.ts";
import { MODULE_DIR } from "./guard.ts";

export const SANDBOX = "/mcp_test";

/** Recreate the sandbox COMP empty. Destroy and create happen in different frames. */
export async function resetSandbox(td: TD): Promise<string> {
  await td.exec(`if op('${SANDBOX}'):\n    op('${SANDBOX}').destroy()`);
  await td.waitFrames(2);
  // No comprehension may use a name defined in the snippet: before Phase 1,
  // td_execute ran statements with separate globals and locals.
  await td.exec(
    `ys = [c.nodeY for c in root.children]\n` +
    `s = root.create(baseCOMP, '${SANDBOX.slice(1)}')\n` +
    // Park it below everything else in /
    `s.nodeX = 0\n` +
    `s.nodeY = min(ys or [0]) - 400`
  );
  return SANDBOX;
}

export async function removeSandbox(td: TD): Promise<void> {
  // Timed on the UI clock, so it still happens while the timeline is paused
  await td.exec(`if op('${SANDBOX}'):\n    run("op('${SANDBOX}').destroy() if op('${SANDBOX}') else None", delayRef=op('/ui'), delayFrames=2)`);
}

export interface McpSession {
  client: Client;
  call(name: string, args?: Record<string, unknown>): Promise<{ text: string; isError: boolean; content: any[] }>;
  close(): Promise<void>;
}

/** Spawn dist/index.js (what users run) pinned to the test TD's port. */
export async function spawnServer(port: number): Promise<McpSession> {
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [resolve(MODULE_DIR, "dist", "index.js")],
    env: { ...process.env, ACRO_TD_MCP_PORT: String(port) } as Record<string, string>,
    stderr: "pipe",
  });
  const client = new Client({ name: "acro-td-mcp-live-tests", version: "0.0.0" });
  await client.connect(transport);
  return {
    client,
    async call(name, args = {}) {
      const result = await client.callTool({ name, arguments: args });
      const content = result.content as any[];
      return { text: content.find((c) => c.type === "text")?.text ?? "", isError: Boolean(result.isError), content };
    },
    close: () => client.close(),
  };
}
