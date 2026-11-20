/**
 * Acro TD Core MCP Server
 * Wraps the AcroMCP HTTP API inside TouchDesigner as native MCP tools.
 * The tools live in server.ts; this file only starts the server on stdio.
 */

import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { AcroMCPClient } from "./client.ts";
import { createServer } from "./server.ts";

async function main() {
  const server = createServer(new AcroMCPClient());
  await server.connect(new StdioServerTransport());
}

main().catch(console.error);
