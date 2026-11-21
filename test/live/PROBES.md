# What TouchDesigner does: probe results

Answers to questions the rework's design depends on, measured in the isolated test TouchDesigner on 2026-11-19.
`probes.ts` produces most of them (`ACRO_TD_LIVE=1 node test/live/probes.ts`); the rest were checked by hand with
the same guarded connection. Official builds only:

| Build | Python | Result |
| --- | --- | --- |
| 2025.32820 (the project's build) | 3.11.10 | as below |
| 2025.33070 | 3.11.15 | identical, except `localaddress` exists |

## Undo

| Question | Answer |
| --- | --- |
| Is undo recording on while AcroMCP handles a request? | **No.** `ui.undo.state` is `False` in the Web Server DAT callback and in a deferred `run()`, though `ui.undo.globalState` is `True`. Nothing AcroMCP changes today can be undone. |
| Does `ui.undo.startBlock()` record anyway? | Yes. A block records one step named after the block, for creates and parameter changes alike. |
| Does an empty block leave an entry? | No. Wrapping read-only requests costs nothing. |
| Do nested blocks make several steps? | No. They collapse into one step named after the outer block. |
| Does closing the block in `finally` after an exception work? | Yes: one step, with the changes made before the exception. |
| Is a change deferred with `run()` from inside a block part of it? | **No**, and it isn't recorded at all. Deferred writes need their own block. |
| Does one undo revert the whole block? Does redo bring it back? | Yes, and yes. |
| `startBlock(..., enable=False)`? | Records nothing. |
| Which end of `ui.undo.undoStack` is newest? | The first: `undoStack[0]`. |

**For Phase 1:** wrap every write route in `startBlock('AcroMCP: <tool>')` / `endBlock()` in a `try/finally`. Reads
can share the wrapper since empty blocks vanish. Anything a route defers with `run()` opens its own block.

## Errors

| Situation | `errors()` | `warnings()` | `scriptErrors()` |
| --- | --- | --- | --- |
| A DAT Execute callback raises | empty | empty | the traceback; also on the parent with `recurse=True` |
| A Text DAT's `run()` raises (from a deferred `run`) | empty | empty | empty (the traceback only reaches the textport) |
| A GLSL TOP's shader fails to compile | empty | `The GLSL Shader has compile errors (Use Info DAT to see details).` | empty |

A new GLSL TOP docks three DATs: `<name>_compute`, `<name>_pixel` and `<name>_info`. On a compile failure the
`_info` DAT holds the details:

```
Vertex Shader Compile Results:

Compiled Successfully

=============
Pixel Shader Compile Results:
ERROR: /mcp_test/bad_glsl_pixel:2: 'undefinedThing' : undeclared identifier
ERROR: 1 compilation errors.  No code generated.
```

**For Phase 1:** `td_errors` must read `scriptErrors(recurse=True)` and `warnings(recurse=True)` as well as `errors()`,
and append a GLSL operator's `_info` text when it has a compile warning. With `errors()` alone it reports a broken
callback and a broken shader as clean.

## Loading `acromcp_core`

- The extension imports `acromcp_core` from the synced Text DAT in `/AcroMCP` once that DAT exists
  (`<module '/AcroMCP/acromcp_core'>`). Without it, the extension falls back to the file next to `AcroMCP.py`.
- **Pulsing Reinit Extensions doesn't re-run the extension module.** It makes a new instance of the same class, so
  module-level code such as `core = _loadCore()` only runs again when the extension DAT's text changes or the tox
  reloads.
- **Editing `scripts/acromcp_core.py` reloads the extension**, but only when the core came from the DAT: TD tracks
  the DAT import, re-runs the module and reinitializes within about 15 frames. A core loaded through the file
  fallback isn't tracked.
- A reinit keeps the port and token: requests carried on across both reloads with the same token.

## Web Server DAT

- **It cooks every frame while active**, like TD's other network DATs, whether or not requests come in. Measured
  idle cost at 60 fps: median 0.0045 ms a frame, p95 0.022 ms (about 0.03% of the frame). Nothing else in
  `/AcroMCP` cooks while idle. `smoke.test.ts` holds both: only the Web Server DAT cooks, median under 0.05 ms.
  The benchmark gate is therefore "no new idle cooks and no rise in the Web Server DAT's idle cost", not zero cooks.
- **`localaddress`** exists from 2025.33060 on (present on 2025.33070, absent on 2025.32820). It's a string menu of
  the machine's addresses that defaults to `''` (all interfaces), and `127.0.0.1` is one of the values.

## Layout

- **Moving an operator by script leaves its docked operators behind.** Setting a GLSL TOP's `nodeX`/`nodeY` (or
  `nodeCenterX`) moved only the TOP: its `_pixel`, `_compute` and `_info` DATs stayed where they were, still docked.
  Dragging in the network editor moves them together; scripts don't. In the baseline trials, the agent that built
  the T09 cloth left ten docked DATs 400 to 1,450 units from their hosts this way.

**For Phase 3:** layout code must move each host's `docked` operators by the same offset as the host.

## Timing

- `run(code, delayFrames=N)` runs N-1 frames later by `absTime.frame`: the frame that schedules it counts as one.

## Not probed

- Creating and destroying an operator in the same frame (it may crash TD). Try it only in a throwaway
  TouchDesigner, never the test instance.
