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

- **A DAT's text isn't recorded, even inside a block** (checked 2026-11-23): setting `text` on a Table DAT or a Text
  DAT left the undo stack as it was, while a parameter change in the same kind of block added a step. td_dat
  therefore adds `ui.undo.addCallback(fn, info)` inside its block: the step is named after the block, and
  `fn(isUndo, info)` puts the old text back on undo and the new text on redo. `params.test.ts` checks both.
- **A Table DAT's `text` joins its rows with `\r\n`.**

## DATs synced to a file

Checked 2026-11-23 with a Text DAT whose `file` had LF line endings and `syncfile` was on.

- **Setting `text` writes the file at once, within the same request, with CRLF line endings.** That's the
  line-ending churn the baseline T08 agent ran into.
- **Writing the file back with LF straight away sticks:** TouchDesigner reloads it (the text is the same apart from
  line endings) and doesn't rewrite it. So td_dat notes a synced file's line endings before an edit and writes it
  back with those endings afterwards, in the same request.

## Errors

| Situation | `errors()` | `warnings()` | `scriptErrors()` |
| --- | --- | --- | --- |
| A DAT Execute callback raises | empty | empty | the traceback; also on the parent with `recurse=True` |
| A Text DAT's `run()` raises (from a deferred `run`) | empty | empty | empty (the traceback only reaches the textport) |
| A GLSL TOP's shader fails to compile | empty | `The GLSL Shader has compile errors (Use Info DAT to see details).` | empty |

**A shader nothing displays never compiles** (checked 2026-11-23). With Follow off and no viewer on it, a new GLSL TOP
had `totalCooks == 0` and no warning frames later, so its compile error was invisible. `cook(force=True)` from inside
a request compiled it at once: the warning was there on return, and the `_info` text a frame later. `td_errors` and
`td_op` force a cook of GLSL operators that have never cooked.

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

- **Where TouchDesigner docks a new GLSL TOP's DATs** (checked 2026-11-23): with the TOP at (0, 0) and 130×90,
  `_pixel` goes to (0, -120), `_info` to (160, -120) and `_compute` to (320, -120). That's a row 30 units under the
  host, with 30 between them. The layout code (`dock_offsets`) puts docked operators the same way.
- **`getattr(td, 'noiseTOP')` is the operator type,** and 694 names in `td` end in a family. td_build checks a
  type against that list and suggests the closest names.
- **Multi-input operators grow a connector as each one is used.** A GLSL TOP showed 3; a Composite TOP shows one
  more than it has wired. So wiring by index re-reads `inputConnectors` each time.
- **`inputConnectors` also counts spares, so it isn't how many inputs are drawn** (2025.33230, 2026-11-24): with
  one wire in, a GLSL TOP has 3, a Composite or Switch TOP 2, a Null TOP 1, and an unwired Noise TOP 2. The layout
  spreads inputs over the highest wired one instead, so a chain through a GLSL TOP stays level.

## Annotations

Checked on 2025.33230, 2026-11-24, in a scratch COMP of the test TD.

- **`create(annotateCOMP, 'name')` ignores the name:** the new one is `annotate1`, `annotate2`, ... Renaming it
  afterwards sticks.
- **A script-made annotation starts as Mode `comment` with a red back colour** (1, 0, 0). Ones made in the network
  editor are Mode `annotate`, grey 0.45, so td_build sets both.
- **The title bar is inside the box:** `Titleheight` (30) at the top of `nodeHeight`, with the body under it. The
  body text is about 18 units a line and 6 a character at the default `Bodyfontsize` of 10, wrapped to the width,
  and drawn behind the operators (`layerzone` belowgrid). `acromcp_core.frame_header` leaves room for it.
- **Moving or resizing one by script doesn't drag the operators inside;** only dragging in the editor does.
- **`enclosedOPs` is a list property on the annotation,** and `enclosedBy` on an operator lists the annotations
  around it. TDMCP's agent's annotations enclose their hosts' docked DATs too.
- **`create(annotateCOMP)` ends the open undo block** (`endBlock()` afterwards raises "Cannot end non existent undo
  operation"). Renaming it and setting its parameters, position and size don't. With two nested blocks open, it
  ends one and the other still closes as one step holding everything, so td_build opens a spare level before
  each annotation it makes.
- **Its insides are new operators too** (an `annotation` panel with its own scripts), so the scan for what a write
  made drops anything inside a new annotation.
- **An unwired filter has an error straight away** ("Not enough sources specified" on a Null TOP with no input),
  which the check after a write reports.

## Network editor (Follow)

Probed on 2025.32820 with `scratchpad` scripts. The behaviour is covered by `follow.test.ts`.

- **`op(id)` takes an operator id.** Ids are handed out in creation order and never reused, so the ids above
  the highest one seen are exactly the new operators. A destroyed operator leaves a gap: six ids were missing
  between the project's highest id and the next new operator.
- **But the gaps can be huge, so don't walk ids to find new operators** (found 2026-11-23). After a session that
  made and destroyed hundreds of throwaway operators outside any write, the next new operator's id was 1,562 above
  the highest one AcroMCP had seen. A walk upward from there that gave up after 256 misses never found anything
  again, and every check after a write went quiet. Now each write takes the highest existing id before it runs
  and collects every operator above it afterwards (`highest_id`, `made_since`): two passes over all operators.
- **Finding the highest id is cheap.** `max(o.id for o in root.findChildren(includeUtility=True))` took 1.2 ms
  over 6,130 operators. 64 `op(id)` lookups took 0.02 ms.
- **`pane.x`, `pane.y` are the network point at the pane's centre.** Values set read back exactly, and setting
  them leaves the zoom alone.
- **`pane.home(zoom=False, op=X)` halves the zoom on every call** (0.806, then 0.403, then 0.202). It
  centres X 200 px (divided by the zoom) left of the pane's centre, which is half the parameter panel's width.
  Follow sets `x` and `y` itself instead.
- **A new `pane.owner` takes effect a frame later, with that network's saved view.** `x`/`y` set in the same
  script land in the old network's saved view instead. Follow changes the owner, then pans two frames later.
- **A network can open at its saved zoom**, 9.4 in one case, and a fresh COMP at about 11. In the T11 run the
  pane stayed on a COMP that was destroyed and remade at the same path, so it never changed network and kept
  the 11× zoom. Follow caps the zoom at 1 whenever it moves the view.
- **Follow waits two frames after a write before it touches the editor.** Embody had TD hang on editor work
  (pane owner, selection) done in the same frame as the change, on 2025.32460 (their issue #57). Not seen
  here, but the wait is cheap. `follow.test.ts` checks the pane is still untouched the frame after a write.

## Timing

- `run(code, delayFrames=N)` runs N-1 frames later by `absTime.frame`: the frame that schedules it counts as one.
- **Pausing the timeline stops every clock except `/ui`'s.** With the root paused, `absTime.frame`,
  `root.time.frame`, `/sys` and even `op('/ui').time.absFrame` stood still. Only `op('/ui').time.frame` kept
  counting, about 62 a second, and it loops from 1 to 600.
- **So a delayed `run()` waits for play unless it's timed on `/ui`.** With the root paused, `delayFrames=2` on
  the default clock and with `delayRef=op('/sys')` hadn't fired 1.5 s later; both fired as soon as play was
  pressed. `delayRef=op('/ui')` fired at once. TDMCP found the same on 2025.33230. A paused timeline is how
  TD usually sits while you edit, so Follow and the sandbox teardown use `/ui`, and `td.waitFrames` counts
  `/ui` frames, adding back the wraps.
- td_view's deferred captures are timed on `/ui` too. `view.test.ts` checks that a capture with
  `delay_frames: 10` comes back with the timeline paused.

## Images (td_view, td_values)

Probed 2026-11-23 on 2025.32820, with scratchpad scripts. `view.test.ts` covers the behaviour.

- **A Select TOP captures any TOP within one request.** Point `par.top` at it, set a custom resolution,
  `cook(force=True)`, then read it back: the pixels are that frame's, even for a Noise TOP created in the same
  request. AcroMCP keeps one, `view_select`. It uses mipmap input filtering, so a downscale averages pixels instead
  of skipping them, and an `rgba8fixed` format, so readbacks are always four channels from 0 to 1.
- **Costs at 512×288:**
  - `numpyArray()` takes about 2 ms. The first readback after a cook can stall about 30 ms while the GPU catches up.
  - TouchDesigner's own JPEG encoder (`saveByteArray('.jpg', quality=0.8)`) takes 4.7 ms for 15 KB. At quality 1.0
    it took 27 ms.
  - OpenCV (`cv2`, which TouchDesigner bundles, along with PIL) took 3.8 ms for 16 KB from an array already read back.
    One readback serves both the blank check and the encode.
  - PNG is fine for viewers (2 to 5 KB) and far too big for pictures (66 KB from OpenCV, 295 KB from TD).
- **An OP Viewer TOP doesn't draw within the request,** and how many frames it needs varies. A CHOP graph was black
  3 frames on and drawn by 10; a table had barely started at 10. So td_view looks every few frames until something
  covers the image and the covered share stops changing (`viewer_settled`), with about 25 frames at most.
  Captures took 100 to 220 ms.
- **What the viewer draws:** a DAT's viewer is a table on a dark background. A container COMP with the default
  background alpha of 0 draws as black.
- **On a POP, `numPoints` and `numPrims` are methods; on a SOP they're properties.** A SOP's `computeBounds()`
  returned an empty box (all zeros) for a sphere, even after it cooked, so td_values leaves SOP bounds out when
  they're empty.
- **Some parameters have no page** (`par.page` is None); code that reads `par.page.name` must check first.

## Not probed

- Creating and destroying an operator in the same frame (it may crash TD). Try it only in a throwaway
  TouchDesigner, never the test instance.
