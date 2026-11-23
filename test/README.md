# acro-td-mcp tests

Four layers. The first two run anywhere, CI included. The other two need a running TouchDesigner, and only ever use a separate test instance.

| Layer | Where | Run | Needs TD |
| --- | --- | --- | --- |
| Node unit tests | `test/unit/` | `npm test` | No |
| Python unit tests | `test/py/` | `npm run test:py` | No |
| Live tests | `test/live/` | `ACRO_TD_LIVE=1 npm run test:live` | Test instance |
| Benchmark and agent trials | `test/bench/`, `test/trials/` | See their READMEs | Test instance |

Run `npm run typecheck` as well; CI runs it with the unit tests (`.github/workflows/mcp-test.yml`).

## Unit tests

- **Node** (`node:test`, no extra dependencies) runs the real MCP server from `src/server.ts` against `helpers/fake-td.ts`, a stand-in AcroMCP on a free port. Nothing touches TouchDesigner or the network.
- **`tools.test.ts`** snapshots what the model sees at connect (`snapshots/tools-list.json`) and holds it to a byte budget (`snapshots/budget.json`). After an intended change, run `UPDATE_SNAPSHOTS=1 npm test` and review the diff. Lower the budget by hand when a phase shrinks the list; never raise it to make a test pass.
- **`dist.test.ts`** starts the committed bundle over stdio and checks it lists the same tools as `src/`.
- **Python** (stdlib `unittest`) tests `scripts/acromcp_core.py`, the TD-free logic `AcroMCP.py` imports. It also runs under TouchDesigner's own Python:

  ```
  "C:\Program Files\Derivative\TouchDesigner\bin\python.exe" -m unittest discover -s test/py -t test/py
  ```

- Tests marked `todo` describe behaviour a later phase adds. They run and report, but don't fail the suite.

## Live tests

They run the built server (`dist/index.js`) against a TouchDesigner that loads this checkout's modules.

1. Start it: `powershell -File scripts\dev\td-test.ps1` from the repo root. It points every `ACRO_TD_*` variable at this checkout for that TouchDesigner only, and opens this checkout's `AcroCore.toe`. Don't save the project there.
2. Rebuild if `src/` changed: `npm run build`.
3. Run `ACRO_TD_LIVE=1 npm run test:live`.

`lib/guard.ts` skips the suite unless every check passes:

- exactly one registered TouchDesigner has this checkout as its project folder;
- that TouchDesigner was started by `td-test.ps1`;
- it loads AcroMCP from this module;
- its extension DAT matches `scripts/AcroMCP.py`.

Your main TouchDesigner can't pass these checks.

Tests build inside `/mcp_test` (`guides.test.ts` in `/guide_test`), recreated empty at the start and removed at the end. Setup and checks send `undo: false`, so they stay out of TD's undo history. Setup and checks go through raw HTTP (`lib/td.ts`), never through the tool under test.

`probes.ts` answers design questions about TouchDesigner, such as undo blocks, script errors and GLSL compile logs. Run `ACRO_TD_LIVE=1 node test/live/probes.ts`; results are kept in `live/PROBES.md`.

## Claude sessions against the test instance

`powershell -File scripts\dev\claude-test.ps1` starts Claude Code with the same variables, so `.mcp.json` runs this checkout's MCP server against the test TouchDesigner.
