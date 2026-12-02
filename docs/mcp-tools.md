---
last_reviewed: 2026-11-23
---

# MCP Tools

Every tool the Acro TD MCP server registers. For the request and reply of each HTTP route underneath, see the [HTTP API Reference](http-api).

## What every tool shares

- **Failed calls are marked as failed.** An error from TouchDesigner, or no answer within 60 seconds, comes back as a failed tool call with the reason. A Python failure comes with a traceback that starts at your code. `ACRO_TD_MCP_TIMEOUT_MS` changes the time limit.
- **Wrong names get suggestions.** A missing operator says where its path stops matching and lists the closest names there. A wrong parameter name lists the closest real ones, and a bad menu item lists the items.
- **One call is one undo step.** Every tool that changes TouchDesigner makes a single step, such as `AcroMCP: td_build`, so Ctrl+Z takes back the whole call.
- **Writes report a check.** `td_execute`, `td_set_par`, `td_dat`, `td_build` and `td_arrange` add a `check` to their reply when something is off:
  - overlaps, operators left at 0,0, and docked operators far from their host, for what the call made or moved;
  - errors, for everything it touched. New operators are cooked first, so their errors show at once.
- **Follow.** With the `Follow` parameter on (the default), the network editor glides to what a write made or changed; see [Follow](#follow).
- **Replies are compact JSON.** Tools are annotated as reading or changing TouchDesigner. At connect, the server sends a short set of instructions naming the traps that cost agents the most calls.

---

## Connection

### `td_health`

The build, the build the project was saved with, the project, the target and current frame rate, whether the timeline is playing, perform mode, whether Follow and Annotate are on, and TouchDesigner's Samples folder.

A paused timeline matters: it stops feedback and simulations, and delayed `run()` calls wait for play unless they use `delayRef=op('/ui')`.

### `td_instances`

Every TouchDesigner instance registered in the instance registry, and which one this server talks to.

**How the server picks one:**
1. The project that holds the working directory wins. Of several, the deepest wins, so a git worktree inside the main checkout picks the worktree's TouchDesigner.
2. Failing that, the project nearest below the working directory.
3. Failing that, the first one running.

It then stays with that TouchDesigner by process id.

The access tokens in the registry never appear in any reply.

---

## Python

### `td_execute`

Run Python in TouchDesigner.

| Arg | Description |
|-----|-------------|
| `code` | Python source |
| `from_op` | The operator the code runs as (default `/`) |

**Results:** a lone expression returns its value. For statements, the last line's value comes back when it's an expression, as in a notebook cell. `print()` output comes back as `stdout`.

**Namespace:** the code shares one namespace, so its functions and comprehensions see its own names. `me` is `from_op`, and relative `op()` paths and `parent()` resolve from it.

**Failure:** an exception fails the call with its traceback, starting at the code's own lines, and anything printed before it.

---

## Looking

### `td_op`

**By default,** an operator's summary:
- type, wires, flags, node box, dock, and docked operators;
- a line about its output: a TOP's resolution, a CHOP's channels, point counts, a DAT's size;
- its errors, script errors and shader compile errors;
- the component's custom parameters and every parameter changed from its default, with any expression, bind or export.

| Arg | Description |
|-----|-------------|
| `path` | The operator |
| `pars` | A name pattern (`resolution*`, `tx ty`): the matching parameters in full, with value, default, label, style, page, menu items and limits |
| `type` | Instead of `path`: an operator type such as `blurTOP`, to learn its parameter names before making one |
| `all` | Every parameter, not just changed ones |

### `td_children`

The operators under a path.

| Arg | Default | Description |
|-----|---------|-------------|
| `path` | `/` | Parent |
| `depth` | `1` | How deep |
| `type` | — | A family (`TOP`), a type (`noiseTOP`) or part of one (`glsl`) |
| `name` | — | Pattern, e.g. `noise*` |
| `tags` | — | Comma-separated tags |
| `wires` | `false` | Each operator's inputs too, listed in signal order |

### `td_view`

See any operator: a TOP's image, or the viewer of a CHOP, SOP, DAT or panel. The image comes back in the reply for the model to look at, followed by a line saying what it is.

| Arg | Default | Description |
|-----|---------|-------------|
| `path` | — | Any operator |
| `size` | `medium` | Longest side: `small` 256, `medium` 512, `large` 1024 px (never larger than a TOP itself) |
| `delay_frames` | `0` | Frames to wait first, e.g. to let a simulation run |
| `pulse` | — | Parameters to pulse first, as `"/path/op.par"`, e.g. a reset |
| `save` | `false` | Save to a file and return its path instead of the image |

**How images are made:**
- A TOP is JPEG, about 15 KB at 512 pixels, and comes back in the same request.
- Viewers are PNG, captured a few frames later.
- Waits run on the UI clock, so they work while the timeline is paused.
- A note says when the image is all black, one flat colour, or transparent.

### `td_values`

Numbers instead of a picture.

| Arg | Default | Description |
|-----|---------|-------------|
| `path` | — | The operator |
| `grid` | `4` | Cells per side of a TOP's colour grid |
| `compare_to` | — | Another operator of the same family; adds the difference |

**By family:**
- **TOP:** mean, range, and a grid of cell colours with the top row first.
- **CHOP:** each channel's minimum, maximum, mean and last value.
- **SOP and POP:** point and primitive counts.
- **DAT:** the first rows.
- **COMP:** its children by family.

### `td_errors`

Errors, warnings, Python script errors and shader compile errors at a path and below (`path`, default `/`; `recurse`, default `true`).

- **Python script errors** cover failing callbacks and extensions, which `errors()` alone never shows.
- **A failed GLSL shader** gets the compile log from its `_info` DAT. A GLSL operator nothing has displayed yet is compiled first.
- **From `/`,** TouchDesigner's own networks are left out.

### `td_layout`

A component's children with positions, sizes, and the host of each docked operator (`path`, default `/`). With `space: [width, height]`, it also returns `empty`, a clear spot that size.

### `td_editor`

What the user's network editor shows: the network, the view (x, y, zoom), the current operator and the selection.

### `td_perf`

The target and current frame rate, the frame time, how many operators under a path cooked lately, and the slowest of them with CPU and GPU time (`path`, default `/`; `top`, default 10).

---

## Changing

### `td_build`

Create, set and wire a group of operators in one call and one undo step.

```json
{"parent": "/project1", "ops": [
  {"name": "noise1", "type": "noiseTOP", "pars": {"period": 4}},
  {"name": "level1", "type": "levelTOP", "inputs": ["noise1"], "pars": {"opacity": {"expr": "0.5"}}},
  {"name": "out1", "type": "nullTOP", "inputs": ["level1"]}
]}
```

**Each operator takes:**
- `name`;
- `type`, which you leave out to update one that exists;
- `pars`, with the same values as `td_set_par`;
- `inputs`: names or paths in order. `null` leaves one open, and `[]` disconnects them all;
- optionally `at: [x, y]`.

**Checked first:** everything is checked before anything changes, including types (with the closest names for a typo) and inputs. Wires stay within one network.

**Safe to re-run:** an operator that exists with the same name and type is updated, not duplicated.

**Placement:** new operators are laid out the way `td_arrange` does it, just right of whatever feeds them or in clear space, clear of other operators and annotations. If a setting fails, the rest is still built and the failed call lists what to fix.

**Annotations:** `annotate` frames groups of operators, one annotation per functional group:

```json
{"parent": "/project1", "ops": [...], "annotate": [
  {"title": "Pressure solve", "body": "Jacobi iterations; Passes sets how many.", "ops": ["divergence", "pressure", "p_fb"]}
]}
```

- Each annotation is named `annot_` plus its title (`annot_pressure_solve`), so a re-run updates it.
- Its operators are laid out together inside it, and it's sized around them with room for its title and body.
- An annotation's `ops` can name operators the build makes or ones already in the network. An operator goes in one annotation. To frame only existing operators, leave out the build's own `ops`.
- If an annotation's operators are spread out, so its box would cover another annotation or an operator it doesn't frame, the whole network is laid out again as [`td_arrange`](#td_arrange) does: each group inside its annotation, the annotations in rows, with Selects where they help. The reply lists those annotations under `gathered`, how many operators moved under `arranged`, and any Selects made under `selects`. This happens when a network is arranged first and annotated last.
- The annotation remembers what it frames, and `td_arrange` keeps exactly those operators inside it.
- `color` is optional: `blue`, `green`, `amber`, `purple`, `teal`, `red` or `grey`, muted so operators and text stay readable. Give groups that do the same kind of work the same colour. A new annotation without one takes the next colour no other annotation in the network has. Over HTTP, `[r, g, b]` (0 to 1) works too.
- With **Annotate** off (the component's MCP page), annotations are skipped and the reply says so.

The reply lists them under `annotated`.

### `td_arrange`

Tidy a component's network (`path`), or just the operators named in `ops`.

**The layout keeps wires off operators:**
- Wired operators go in columns, left to right in wire order. A source sits just left of what it feeds.
- A wire that skips columns keeps a lane clear through each column it passes.
- Each operator lines up with the input whose wire is longest, so long wires run straight.
- Docked DATs go under their host in TouchDesigner's order, running right as TouchDesigner places them, or left when that keeps a wire off them.
- Unwired operators go in rows underneath.

**Annotations:** a whole network keeps each annotation's operators together inside it, and resizes it around them.
- An annotation `td_build` made frames exactly the operators `td_build` gave it, even if its box has since been stretched over others.
- Any other annotation frames what's inside it: each operator goes to the smallest one around it, and annotations inside others stay inside.
- An annotation around nothing keeps its size and goes with the unwired operators.

**Annotations go in rows like text,** in the order data flows between them (through wires, or a parameter naming another group's operator, as a Select's does), no wider than about twice the height:
- Annotations in a row line up at the top and match heights.
- A row never breaks where a wire would have to run back from one row to the next: groups wired together stay together, laid out as above, so groups fed side by side can stack. Groups with nothing between them fill the rows, and ones with no links at all go last.
- Of that and placing each annotation on its own, it takes whichever is tidier: more compact, closer to the shape, and with fewer wires over operators or over an annotation's title.

**Selects:** a long chain of annotated groups can't wrap into rows without wires running back across them. So each wire that would run back becomes a Select of its source, named `select_<source>`, inside the annotation it feeds (and on that annotation's list of operators), and the rows wrap. One Select serves every operator in that annotation that the source fed. Selects are made only for TOPs, CHOPs, POPs, SOPs and MATs (a Select DAT reshapes tables), and only when the result scores better than the layout without them. The reply lists them under `selects`. It's all one undo step.

With `selects: false` every wire stays, so a long chain stays one wide row, and the reply says what Selects would do:

```json
{"size": [6570, 1029], "annotations": 5,
 "hint": "6.4:1 wide. Without \"selects\": false the annotations wrap into rows, about 1.1:1, with 3 Selects in place of wires"}
```

A whole network keeps its top-left corner. Named operators move to the nearest clear spot, and annotations stay where they are.

A wire that changes rows right beside a docked GLSL TOP can't always miss its DATs. Wires between annotated groups may cross a member, most of all when one operator feeds several operators in another group: a group stays together even when that costs a crossing.

### `td_set_par`

Set parameters on one operator from a map: `{"path": "/project1/noise1", "pars": {...}}`.

**Each value is one of:**
- a constant; a menu takes an item's name or label;
- `{expr}` or `{bind}`;
- `{reset: true}`, `{pulse: true}`, or `{unbind: true}` (keep the current value as a constant);
- for a sequence's name, a list of blocks, e.g. `vec: [{"name": "uTime", "valuex": {"expr": "absTime.seconds"}}]`.

If some fail, the rest are still set, and the failed call says which were set.

### `td_dat`

Read a DAT, or edit it.

| Arg | Description |
|-----|-------------|
| `path` | The DAT |
| `range` | `[first, last]`, from 1: lines of a text DAT, rows of a table |
| `text` | New text for the whole DAT, or for `range`; a table takes tab-separated rows |
| `find`, `replace` | Replace every match; finding none fails the call |

**Synced DATs:** a DAT synced to a file keeps the file's line endings. TouchDesigner would otherwise rewrite the file with CRLF, so every line shows as changed in git.

### `td_panel_click`

Click a panel COMP at `u`, `v` (0 to 1 from its bottom-left), with `clicks` (default 1) and `button` (`left`, `middle` or `right`).

---

## Reference

### `td_guide`

Curated TouchDesigner workflows and traps from `reference/`. With no `topic`, the main guide; topics cover operators, rendering, GLSL, patterns, POPs, networking, audio and more. Read from disk, with no TouchDesigner round trip.

### `td_help`

TouchDesigner's official documentation for an operator (`Noise CHOP`), a Python class (`Par Class`) or a topic.

**Where it comes from:** the offline help of the TouchDesigner that's running, wherever it's installed, falling back to docs.derivative.ca.

**Size:** long pages are cut at 12,000 characters, with a list of their sections; `section` returns one part, such as `Parameters`.

**`live`:** lists the class's Python members, with the first line of each one's documentation, from the running TouchDesigner.

---

## Follow

With `Follow` on (the component's MCP page; on by default), each write brings its result into view in the first network editor.

**Timing:** it waits two frames on the UI clock, so it works with the timeline paused and stays clear of the frame that made the change.

**Moving:**
- Within a network it glides over `Follow Time` seconds (default 0.5; 0 jumps), timed by the clock, so a heavy
  scene drawing at 15 fps still gets there on time, in fewer steps. Into another network it cuts.
- It moves only when the work is out of view, zooms out to fit, and never zooms past 1.
- It stops gliding the moment you pan, zoom or change network.

Nothing is added to the scene, and reads, perform mode and work inside TouchDesigner's own networks never move the view.

---

## Annotate

With `Annotate` on (the component's MCP page; on by default), `td_build` frames the groups an agent names in `annotate`. The server's instructions ask agents to put their notes there, as a short title and a line or two of body for each functional group, rather than in text DATs.

Turn it off to keep agents' builds unframed: `td_build` then skips `annotate` and says so in its reply, and `td_health` reports `annotate: false`.

---

## Adding a tool

1. Add the route to `scripts/AcroMCP.py`: a handler, and an entry in `self.routes`. Put logic that doesn't need TouchDesigner in `scripts/acromcp_core.py`, with a test in `test/py/`.
2. Add a typed method to `src/client.ts`.
3. Register the tool in `src/server.ts`, with a zod schema, `annotations` (`readOnlyHint`, plus `destructiveHint` for writes) and a short description.
4. Run `npm test`. The tool list snapshot changes (`UPDATE_SNAPSHOTS=1 npm test`), and the budget for what the model reads, in `test/unit/snapshots/budget.json`, has to hold.
5. Add a live test in `test/live/`, run `npm run build`, and commit `dist/`.

Pure documentation tools, like `td_guide`, skip steps 1 and 2.
