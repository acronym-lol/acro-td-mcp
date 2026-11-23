/**
 * Runs the real MCP server (createServer) against a fake TD, connected to an
 * SDK client over an in-memory transport. No stdio, no TouchDesigner.
 */

import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { AcroMCPClient, type ClientOptions } from "../../../src/client.ts";
import { createServer, type ServerOptions } from "../../../src/server.ts";
import { createHelp } from "../../../src/help.ts";
import { startFakeTD, type FakeTD } from "./fake-td.ts";

export interface Harness {
  td: FakeTD;
  mcp: Client;
  /** Call a tool and return the text of its first text block, isError, and all the content. */
  call(name: string, args?: Record<string, unknown>): Promise<{ text: string; isError: boolean; content: Content[] }>;
  close(): Promise<void>;
}

export interface Content { type: string; text?: string; data?: string; mimeType?: string }

export async function startHarness(options: ServerOptions = {}, clientOptions: ClientOptions = {}): Promise<Harness> {
  const td = await startFakeTD();
  const client = new AcroMCPClient({ registryPath: td.registryPath, cwd: td.dir, port: "", pollMs: 5, ...clientOptions });
  // Offline help off and no network, unless a test passes its own
  const server = createServer(client, { help: createHelp({ dir: null, fetch: noNetwork }), ...options });

  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  await server.connect(serverTransport);
  const mcp = new Client({ name: "acro-td-mcp-tests", version: "0.0.0" });
  await mcp.connect(clientTransport);

  return {
    td,
    mcp,
    async call(name, args = {}) {
      const result = await mcp.callTool({ name, arguments: args });
      const content = result.content as Content[];
      return { text: content.find((c) => c.type === "text")?.text ?? "", isError: Boolean(result.isError), content };
    },
    async close() {
      await mcp.close();
      await server.close();
      await td.close();
    },
  };
}

export const noNetwork: typeof globalThis.fetch = async () => {
  throw new Error("network disabled in unit tests");
};
