/**
 * The MCP server: every td_* tool, wired to an AcroMCP client.
 * index.ts starts it on stdio; tests run it over an in-memory transport.
 */

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { resolve, dirname } from "path";
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import type { AcroMCPClient, TDInstance } from "./client.ts";
import { createHelp, type Help } from "./help.ts";
import { ok, text, fail, image } from "./reply.ts";

/** reference/ next to src/ or dist/, whichever this file was loaded from. */
export const DEFAULT_REFERENCE_DIR = resolve(dirname(fileURLToPath(import.meta.url)), "..", "reference");

export const VALID_TOPICS = ["operators", "rendering", "glsl", "patterns", "pops", "networking", "audio"] as const;

// AcroMCP-VERSION.json's version, put in by build.mjs; "dev" when running from src/
declare const __ACRO_MCP_VERSION__: string | undefined;
export const VERSION = typeof __ACRO_MCP_VERSION__ === "string" ? __ACRO_MCP_VERSION__ : "dev";

/** What the model reads once, at connect: where to look things up, and the traps that cost the most calls. */
export const INSTRUCTIONS = `Tools for the running TouchDesigner (TD). td_guide has workflows and reference; td_help has the official page for an operator or class.
Traps:
- Parameter names are the internal ones (resolutionw, not Resolution); menus take the item name. A wrong name gets the closest ones.
- A GLSL compile failure is only a warning on the TOP, and a failing Python callback is a script error; td_errors reports both, with the compile log.
- run(..., delayFrames=N) waits for the timeline to play; add delayRef=op('/ui') to run while it's paused. td_health shows whether it's playing.
- Operators made in Python land at 0,0; td_build places what it makes, td_arrange tidies. Writes report overlaps and new errors.`;

// Tool annotations. Hints only: clients may use them to decide what needs approval.
const READS = { readOnlyHint: true } as const;
const WRITES = { readOnlyHint: false, destructiveHint: false } as const;

export interface ServerOptions {
  referenceDir?: string;
  help?: Help;
}

export function createServer(client: AcroMCPClient, options: ServerOptions = {}): McpServer {
  const referenceDir = options.referenceDir ?? DEFAULT_REFERENCE_DIR;
  const help = options.help ?? createHelp({ locate: async () => (await client.health()).samples_folder });

  const server = new McpServer({ name: "acro-td-mcp", version: VERSION }, { instructions: INSTRUCTIONS });

  server.registerTool(
    "td_health",
    {
      title: "Health Check",
      description: "TouchDesigner's build, project, frame rate, and whether the timeline is playing.",
      inputSchema: {},
      annotations: READS,
    },
    async () => ok(await client.health())
  );

  server.registerTool(
    "td_instances",
    {
      title: "List TD Instances",
      description: "Running TouchDesigner instances, and which one this server uses.",
      inputSchema: {},
      annotations: READS,
    },
    async () => {
      const instances = client.getInstances();
      const selected = client.getSelectedInstance();
      const result = {
        cwd: client.workingDirectory,
        selected: selected ? { port: selected.port, project_name: selected.project_name } : null,
        instances: instances.map((inst: TDInstance) => ({
          port: inst.port,
          project_name: inst.project_name,
          project_path: inst.project_path,
          started: inst.started,
          is_selected: selected?.pid === inst.pid,
        })),
      };
      if (instances.length === 0) {
        return text(
          "No TouchDesigner instances registered. Make sure TouchDesigner is running with AcroMCP active.\n" +
          JSON.stringify(result)
        );
      }
      return ok(result);
    }
  );

  server.registerTool(
    "td_execute",
    {
      title: "Execute Python",
      description:
        "Run Python in TouchDesigner. Returns the value of a lone expression, or of the last line if it's an " +
        "expression, like a notebook cell. print() comes back as stdout; an exception fails the call with its " +
        "traceback. me is from_op, and relative op() and parent() resolve from it.",
      inputSchema: {
        code: z.string().describe("Python code"),
        from_op: z.string().optional().describe("Operator the code runs as (me); default '/'"),
      },
      annotations: { readOnlyHint: false, destructiveHint: true },
    },
    async ({ code, from_op }) => ok(await client.execute(code, from_op))
  );

  server.registerTool(
    "td_op",
    {
      title: "Inspect Operator",
      description:
        "An operator's wires, flags, size, problems, custom parameters, and parameters changed from default.",
      inputSchema: {
        path: z.string().describe("Operator path"),
        all: z.boolean().optional().describe("List every parameter, not just changed ones"),
      },
      annotations: READS,
    },
    async ({ path, all }) => ok(await client.getOp(path, all))
  );

  server.registerTool(
    "td_children",
    {
      title: "List Children",
      description: "Operators under a path, filtered by type, name or tag; wires adds inputs, in signal order.",
      inputSchema: {
        path: z.string().optional().describe("Default '/'"),
        depth: z.number().optional().describe("Default 1"),
        type: z.string().optional().describe("Family (TOP), type (noiseTOP) or part (glsl)"),
        name: z.string().optional().describe("Pattern, e.g. noise*"),
        tags: z.string().optional(),
        wires: z.boolean().optional(),
      },
      annotations: READS,
    },
    async ({ path, depth, tags, type, name, wires }) =>
      ok(await client.getChildren(path, depth, tags, { type, name, wires }))
  );

  server.registerTool(
    "td_get_par",
    {
      title: "Get Parameter",
      description: "One parameter's value, default, style, label and page.",
      inputSchema: {
        path: z.string().describe("Operator path"),
        name: z.string().describe("Parameter name"),
      },
      annotations: READS,
    },
    async ({ path, name }) => ok(await client.getPar(path, name))
  );

  server.registerTool(
    "td_set_par",
    {
      title: "Set Parameter",
      description: "Set one parameter to a constant value. A menu takes the item name.",
      inputSchema: {
        path: z.string().describe("Operator path"),
        name: z.string().describe("Parameter name"),
        value: z.union([z.string(), z.number(), z.boolean()]).describe("New value"),
      },
      annotations: { ...WRITES, idempotentHint: true },
    },
    async ({ path, name, value }) => ok(await client.setPar(path, name, value))
  );

  server.registerTool(
    "td_view",
    {
      title: "View Operator",
      description:
        "See any operator: a TOP's image, or the viewer of a CHOP, SOP, DAT or panel. Says when the image is blank.",
      inputSchema: {
        path: z.string().describe("Operator path"),
        size: z.enum(["small", "medium", "large"]).optional().describe("256, 512 (default) or 1024 px"),
        delay_frames: z.number().optional().describe("Frames to wait first"),
        pulse: z.array(z.string()).optional().describe("Pulse these first: '/path/op.par'"),
        save: z.boolean().optional().describe("Return a file path, not the image"),
      },
      annotations: READS,
    },
    async ({ path, ...options }) => {
      const { data, ...about } = await client.view(path, options);
      if (!data) return ok(about);
      return image(data, about.format === "png" ? "image/png" : "image/jpeg", about);
    }
  );

  server.registerTool(
    "td_values",
    {
      title: "Read Values",
      description:
        "Numbers, not a picture: a TOP's mean, range and grid of colours; CHOP channel stats; point counts; " +
        "a DAT's first rows.",
      inputSchema: {
        path: z.string().describe("Operator path"),
        grid: z.number().optional().describe("TOP grid cells per side; default 4"),
        compare_to: z.string().optional().describe("Same-family operator to diff against"),
      },
      annotations: READS,
    },
    async ({ path, grid, compare_to }) => ok(await client.values(path, { grid, compare_to }))
  );

  server.registerTool(
    "td_panel_click",
    {
      title: "Panel Click",
      description: "Click a panel COMP at u,v: 0 to 1 from its bottom-left.",
      inputSchema: {
        path: z.string().describe("Panel COMP path"),
        u: z.number(),
        v: z.number(),
        clicks: z.number().optional().describe("Default 1"),
        button: z.enum(["left", "middle", "right"]).optional(),
      },
      annotations: WRITES,
    },
    async ({ path, u, v, clicks, button }) =>
      ok(await client.panelClick(path, u, v, {
        clickCount: clicks,
        left: (button ?? "left") === "left",
        middle: button === "middle",
        right: button === "right",
      }))
  );

  server.registerTool(
    "td_editor",
    {
      title: "Network Editor",
      description: "What the user's network editor shows: network, view, current and selected operators.",
      inputSchema: {},
      annotations: READS,
    },
    async () => ok(await client.getEditor())
  );

  server.registerTool(
    "td_layout",
    {
      title: "Get Layout",
      description: "A COMP's children with positions and sizes; space finds a clear spot.",
      inputSchema: {
        path: z.string().optional().describe("Default '/'"),
        space: z.array(z.number()).optional().describe("[width, height]"),
      },
      annotations: READS,
    },
    async ({ path, space }) => ok(await client.getLayout(path, space))
  );

  server.registerTool(
    "td_build",
    {
      title: "Build Operators",
      description:
        "Create, set and wire operators in one call, placed tidily. Checked before anything changes; an " +
        "existing operator with that name is updated, so re-running is safe.",
      inputSchema: {
        parent: z.string().describe("COMP to build in"),
        ops: z.array(z.object({
          name: z.string(),
          type: z.string().optional().describe("e.g. noiseTOP"),
          pars: z.record(z.string(), z.unknown()).optional().describe("Values, or {expr} or {bind}"),
          inputs: z.array(z.string().nullable()).optional().describe("In order; [] disconnects"),
          at: z.array(z.number()).optional().describe("[x, y]"),
        })),
      },
      annotations: WRITES,
    },
    async ({ parent, ops }) => ok(await client.build(parent, ops))
  );

  server.registerTool(
    "td_arrange",
    {
      title: "Arrange Network",
      description: "Tidy a COMP's network, or just the named operators: wires left to right, no overlaps.",
      inputSchema: {
        path: z.string().describe("COMP path"),
        ops: z.array(z.string()).optional().describe("Only these"),
      },
      annotations: { ...WRITES, idempotentHint: true },
    },
    async ({ path, ops }) => ok(await client.arrange(path, ops))
  );

  server.registerTool(
    "td_errors",
    {
      title: "Check Errors",
      description: "Errors, warnings, script errors and shader compile errors at a path and below.",
      inputSchema: {
        path: z.string().optional().describe("Default '/'"),
        recurse: z.boolean().optional().describe("Default true"),
      },
      annotations: READS,
    },
    async ({ path, recurse }) => ok(await client.getErrors(path, recurse))
  );

  server.registerTool(
    "td_guide",
    {
      title: "TD Guide",
      description:
        "TouchDesigner workflows and reference; no topic gives the main guide.",
      inputSchema: { topic: z.enum(VALID_TOPICS).optional().describe("Omit for the main guide") },
      annotations: READS,
    },
    async ({ topic }) => {
      const filename = topic ? `${topic}.md` : "guide.md";
      try {
        return text(readFileSync(resolve(referenceDir, filename), "utf-8"));
      } catch {
        return fail(`Could not read reference file '${filename}'. Valid topics: ${VALID_TOPICS.join(", ")}`);
      }
    }
  );

  server.registerTool(
    "td_help",
    {
      title: "TD Help Lookup",
      description:
        "Official docs for an operator ('Noise CHOP'), Python class ('NoiseCHOP Class') or topic.",
      inputSchema: { query: z.string().describe("Operator, class or topic name") },
      annotations: { readOnlyHint: true, openWorldHint: true },
    },
    async ({ query }) => text(await help.lookup(query))
  );

  return server;
}
