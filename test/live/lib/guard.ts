/**
 * Decides whether the live tests may run, and against which TouchDesigner.
 *
 * Every condition must hold, or the suite is skipped with the reason:
 *   1. ACRO_TD_LIVE=1 is set.
 *   2. Exactly one registered TD has this checkout's root as its project folder
 *      (worked out from this file's location, never from the cwd).
 *   3. That TD was started by scripts/dev/td-test.ps1 (ACRO_TD_TEST_INSTANCE=1
 *      in its environment). The main TouchDesigner can never pass this.
 *   4. It runs this checkout's AcroMCP: var('ACRO_TD_MCP') is this module, and
 *      the extension DAT's text matches scripts/AcroMCP.py.
 * Nothing else is ever sent a request.
 */

import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { defaultRegistryPath, normalizePath, readRegistry } from "../../../src/client.ts";
import { sha256, TD } from "./td.ts";

export const MODULE_DIR = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
export const CHECKOUT_ROOT = resolve(MODULE_DIR, "..", "..");

export type Guard = { ok: true; td: TD; port: number; notes: string[] } | { ok: false; reason: string };

let cached: Promise<Guard> | null = null;

export function liveGuard(): Promise<Guard> {
  cached ??= check();
  return cached;
}

async function check(): Promise<Guard> {
  if (process.env.ACRO_TD_LIVE !== "1") {
    return { ok: false, reason: "set ACRO_TD_LIVE=1 to run live tests (needs scripts/dev/td-test.ps1)" };
  }

  const root = normalizePath(CHECKOUT_ROOT);
  const matches = readRegistry(defaultRegistryPath()).filter((i) => normalizePath(i.project_path) === root);
  if (matches.length !== 1) {
    return { ok: false, reason: `expected exactly one TouchDesigner with project folder ${CHECKOUT_ROOT}, found ${matches.length}. Start one with scripts/dev/td-test.ps1` };
  }
  const instance = matches[0];
  if (!instance.token) return { ok: false, reason: "that TouchDesigner's registry entry has no token" };

  const td = new TD({ port: instance.port, token: instance.token });
  const notes: string[] = [];
  try {
    const marker = await td.eval<string | null>("__import__('os').environ.get('ACRO_TD_TEST_INSTANCE')");
    if (marker !== "1") {
      return { ok: false, reason: "that TouchDesigner wasn't started by scripts/dev/td-test.ps1 (no ACRO_TD_TEST_INSTANCE=1)" };
    }

    const mcpVar = await td.eval<string>("var('ACRO_TD_MCP')");
    if (normalizePath(resolve(mcpVar)) !== normalizePath(MODULE_DIR)) {
      return { ok: false, reason: `that TouchDesigner loads AcroMCP from ${mcpVar}, not ${MODULE_DIR}` };
    }

    const local = sha256(readFileSync(resolve(MODULE_DIR, "scripts", "AcroMCP.py"), "utf-8"));
    if ((await td.datHash("/AcroMCP/AcroMCP")) !== local) {
      return { ok: false, reason: "/AcroMCP/AcroMCP's text differs from scripts/AcroMCP.py (is its file sync on?)" };
    }

    const coreLocal = sha256(readFileSync(resolve(MODULE_DIR, "scripts", "acromcp_core.py"), "utf-8"));
    const coreHash = await td.datHash("/AcroMCP/acromcp_core");
    if (coreHash === null) notes.push("no acromcp_core DAT yet: AcroMCP loads the core from the file next to it");
    else if (coreHash !== coreLocal) return { ok: false, reason: "/AcroMCP/acromcp_core's text differs from scripts/acromcp_core.py" };
  } catch (err) {
    return { ok: false, reason: `couldn't talk to the TouchDesigner on port ${instance.port}: ${(err as Error).message}` };
  }

  return { ok: true, td, port: instance.port, notes };
}
