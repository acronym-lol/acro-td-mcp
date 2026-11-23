# Acro TD MCP

[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://acronym-lol.github.io/acro-td-mcp/)

MCP server bridge for TouchDesigner — exposes a Python HTTP server in TD and a Node MCP server that wraps it as native tools for Claude Code.

**Documentation:** https://acronym-lol.github.io/acro-td-mcp/

## Architecture

- **Python side** (`scripts/AcroMCP.py`): `AcroMCP` extension class registers an HTTP webserver inside TD, exposes operator/parameter/network introspection and Python execution endpoints, and writes a registry of running instances to `tempdir/acro-td-mcp-instances.json`.
- **Node side** (`src/index.ts`, tools in `src/server.ts`): MCP server (registered as `acro-td-mcp`) wraps the HTTP API as 18 MCP tools (`td_execute`, `td_op`, `td_build`, `td_arrange`, `td_set_par`, `td_dat`, `td_view`, `td_values`, `td_errors`, `td_guide`, `td_help`, and more). Auto-selects which TD instance to talk to based on current working directory.
- **Logic without TD** (`scripts/acromcp_core.py`): layout, code running, checks and the registry, in plain Python so it can be unit tested.

Every call that changes TouchDesigner is one undo step, and with `Follow` on (the default) the network editor glides to the work. See the [tool reference](https://acronym-lol.github.io/acro-td-mcp/#/mcp-tools).

## Tests

All under `test/`:

| Command | What it runs |
|---------|--------------|
| `npm test` | Node unit tests against a fake TouchDesigner, including the tool list snapshot and its byte budget |
| `npm run test:py` | Python unit tests of `scripts/acromcp_core.py` |
| `ACRO_TD_LIVE=1 npm run test:live` | Live tests against an isolated test TouchDesigner (started by acro-td-core's `scripts/dev/td-test.ps1`; see `test/README.md`); they skip unless a guard confirms it's the test instance |
| `npm run bench` | Latency, reply sizes and frame cost, against `test/bench/baseline.json` |
| `npm run trials` | Agent trials: a Claude session builds each task in `test/trials/specs`; results in `test/trials/RESULTS.md` |

## Using it with Claude Code

The server ships prebuilt in `dist/index.js`, so it only needs Node on your `PATH`. Run `setup.ps1` / `setup.sh` to set `ACRO_TD_MCP`, then point your project's `.mcp.json` at it:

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

Claude Code expands `${ACRO_TD_MCP}` itself, so the file has no machine-specific path and can be committed.

## Build

Only needed after changing `src/`:

```bash
npm install
npm run build
```

Then commit `dist/`. The build also writes `dist/THIRD_PARTY_LICENSES.txt`, the licenses of the packages bundled into `dist/index.js`. In acro-td-core, run the same commands from the repo root; they install and build this module from its own lockfile, and its CI fails if the committed bundle doesn't match the source.

## Environment

- `ACRO_TD_MCP` — set by `setup.ps1` / `setup.sh` to this module's root.
- `ACRO_TD_MCP_PORT` — optional override for which TD HTTP port the MCP client connects to. If unset, the client reads `acro-td-mcp-instances.json` and auto-selects.
- `TD_HELP_PATH` — optional override for where to find TouchDesigner's bundled help files (used by `td_help`).

## Installation

This module is typically installed as a git subtree in the acro-td-core template.

```bash
git subtree add --prefix=modules/acro-td-mcp https://github.com/acronym-lol/acro-td-mcp.git main --squash
```

## Contributing

Issues are welcome here. Pull requests go to [acro-td-core](https://github.com/acronym-lol/acro-td-core) against its `dev` branch; see [CONTRIBUTING.md](CONTRIBUTING.md).
