// The Node client and the TD extension are written separately; this keeps
// every path the client calls backed by a route in AcroMCP.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const moduleDir = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");

function routesInExtension(): Set<string> {
  const source = readFileSync(resolve(moduleDir, "scripts", "AcroMCP.py"), "utf-8");
  const routes = new Set<string>();
  for (const m of source.matchAll(/\('(GET|POST)',\s*'([^']+)'\)\s*:/g)) {
    routes.add(`${m[1]} ${m[2]}`);
  }
  return routes;
}

function pathsInClient(): Set<string> {
  const source = readFileSync(resolve(moduleDir, "src", "client.ts"), "utf-8");
  const paths = new Set<string>();
  for (const m of source.matchAll(/this\.request\(\s*[`"](\/[^`"?$]*)/g)) {
    paths.add(m[1]);
  }
  return paths;
}

test("every path the client calls has a route in AcroMCP.py", () => {
  const routes = routesInExtension();
  const routePaths = new Set([...routes].map((r) => r.split(" ")[1]));
  const clientPaths = pathsInClient();
  assert.ok(routes.size >= 10, `found only ${routes.size} routes; did the route table move?`);
  assert.ok(clientPaths.size >= 10, `found only ${clientPaths.size} client paths; did the client change?`);
  for (const p of clientPaths) {
    assert.ok(routePaths.has(p), `client calls ${p} but AcroMCP.py has no route for it`);
  }
});
