---
last_reviewed: 2026-08-27
---

# Acro TD MCP

MCP bridge for TouchDesigner — exposes scene introspection and Python execution to Claude Code (or any MCP-aware client).

## Architecture

```
Claude Code  →  MCP server (Node, dist/index.js)  →  AcroMCP HTTP API (localhost:54200-54209)  →  TouchDesigner
```

| Layer | Where | Role |
|-------|-------|------|
| **Python** | `scripts/AcroMCP.py` | TD extension. Webserver DAT + HTTP router. Registers each instance in `tempdir/acro-td-mcp-instances.json` |
| **Node** | `src/index.ts` → `dist/index.js` | MCP server. Wraps HTTP endpoints as MCP tools, auto-selects the right TD instance per project |
| **Reference docs** | `reference/*.md` | Served to clients via the `td_guide` tool |

Each TD instance grabs an unused port in 54200–54209 on init. The MCP server picks the matching instance based on the client's `cwd`.

AcroMCP runs any Python it's sent, so it only answers local requests that carry the instance's per-session token from the registry. The MCP server sends it automatically; see [Security](http-api#security) for calling it yourself.

## Quick start

In TD: `AcroMCP` lives at `/AcroMCP` (extension `ext.AcroMCP`, shortcut `op.AMCP`). It's wired automatically when the project loads — no setup needed in-scene.

Outside TD: the Node bundle ships prebuilt in `dist/index.js`, so you only need Node on your `PATH`. The project's `.mcp.json` points Claude Code at it through the `ACRO_TD_MCP` variable that `setup.ps1` / `setup.sh` sets:

```json
{
  "mcpServers": {
    "acro-td-mcp": {
      "command": "node",
      "args": ["${ACRO_TD_MCP}/dist/index.js"]
    }
  }
}
```

After changing `src/`, rebuild with `npm install && npm run build` and commit `dist/`. The licenses of the packages bundled into `dist/index.js` are in `dist/THIRD_PARTY_LICENSES.txt`, which the build writes.

## What it can do

The MCP server exposes 18 tools, all prefixed `td_`. Every call that changes TouchDesigner is one undo step, and with Follow on (the default) the network editor glides to the work.

| Tool | Purpose |
|------|---------|
| `td_health` | Build, project, frame rate, whether the timeline is playing |
| `td_instances` | Running TD instances, and which one this server uses |
| `td_execute` | Run Python, like a notebook cell; failures come back with a traceback |
| `td_op` | An operator's summary, details of matching parameters, or an operator type's parameters |
| `td_children` | Operators under a path, filtered by type, name or tag, with wires |
| `td_set_par` | Set parameters from a map: values, expressions, binds, resets, pulses, sequences |
| `td_dat` | Read or edit a DAT; a synced file keeps its line endings |
| `td_build` | Create, set and wire operators in one call, placed tidily; safe to re-run |
| `td_arrange` | Tidy a network |
| `td_view` | An image of any operator, in the reply |
| `td_values` | Numbers from an operator's output, and the difference from another |
| `td_errors` | Errors, warnings, script errors and shader compile errors |
| `td_layout` | Positions and sizes, and a clear spot |
| `td_editor` | What the network editor shows |
| `td_perf` | Frame time and the slowest operators |
| `td_panel_click` | Click a panel COMP |
| `td_guide` | Curated TouchDesigner workflows and traps (the `reference/` files) |
| `td_help` | Official TD docs: offline help from the running TD first, then docs.derivative.ca; sections and live Python members |

## Using it with Derivative's TDMCP

[TDMCP](https://github.com/TouchDesigner/TDMCP) is Derivative's own MCP server for TouchDesigner. Both components can sit in the same project: TDMCP listens on port 13316 by default, and AcroMCP uses 54200 to 54209. No tool names match. Ours start with `td_`, as in `td_errors`, and TDMCP's have no prefix, as in `get_errors`.

Connect your agent to one of them per project. They do most of the same jobs, so with both connected it has to choose between two tools for nearly everything.

TDMCP also has its own skills, all named `td-*`. They tell the agent to use TDMCP's tools and to build in small steps you've agreed on, while `td_build` makes a whole group of operators in one call. Turn them off when you use this server.

**To use this server** in Claude Code, turn TDMCP off:

- If you have the TouchDesigner plugin, disable it on the Installed tab of `/plugin`. That turns off both its server and its skills.
- If you added TDMCP by hand, run `claude mcp remove touchdesigner` in the project folder, then pulse **Uninstall Skills** on the TDMCP component.

**To use TDMCP instead**, remove the `acro-td-mcp` entry from the project's `.mcp.json`. To turn it off only for yourself, add this to `.claude/settings.local.json`:

```json
{
  "disabledMcpjsonServers": ["acro-td-mcp"]
}
```

Projects made from acro-td-core also have a `CLAUDE.md` and skills that name this server's tools, so update those too.

## Where to go next

- **[HTTP API Reference](http-api)** — Endpoints exposed by the AcroMCP webserver, request/response shapes, the multi-instance registry, error semantics.
- **[MCP Tools](mcp-tools)** — Tool-by-tool input schemas and what each maps to on the HTTP side.

## Environment

| Var | Default | Purpose |
|-----|---------|---------|
| `ACRO_TD_MCP` | (set by `setup.ps1`/`setup.sh`) | Module root on disk |
| `ACRO_TD_MCP_PORT` | unset | Force the MCP client to talk to a specific TD HTTP port instead of auto-selecting from the registry. The token still comes from that port's registry entry |
| `ACRO_TD_MCP_TIMEOUT_MS` | `60000` | How long a request to TouchDesigner may take before the tool call fails |
| `TD_HELP_PATH` | unset | Override where to find TouchDesigner's bundled offline help (consumed by `td_help`). Otherwise it comes from the running TD's Samples folder |

## Installation

```bash
git subtree add --prefix=modules/acro-td-mcp https://github.com/acronym-lol/acro-td-mcp.git main --squash
```
