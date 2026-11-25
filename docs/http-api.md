---
last_reviewed: 2026-11-23
sidebar_label: 'HTTP API Reference'
---

# AcroMCP

AcroMCP is the HTTP API inside TouchDesigner that the MCP server talks to. Its JSON endpoints run Python, inspect and build operators, set parameters, edit DATs, capture images, read values, tidy networks and report errors. Every change it makes is one undo step.

## Overview

| Property | Value |
|----------|-------|
| **Extension** | `AcroMCP` |
| **Script** | `modules/acro-td-mcp/scripts/AcroMCP.py` |
| **Base class** | `CallbacksExt`, `AcroVersionExt` |
| **TD Location** | `/AcroMCP` |
| **Server Port** | `54200-54209` (auto-assigned) |
| **Response Format** | JSON |

## Multi-Instance Support

AcroMCP supports running multiple TouchDesigner instances simultaneously. Each instance automatically registers itself in a shared registry and is assigned a unique port.

### How It Works

1. **On startup**, AcroMCP reads the instance registry from the temp directory
2. **Drops entries whose process has exited.** An entry for a running TD is always kept
3. **Finds an available port** in the range 54200-54209, skipping ports other instances have registered, ports Windows has reserved, and ports something else is already listening on
4. **Registers itself** with project name, path, port, PID and a fresh random token
5. **On extension reload** (for example after editing `AcroMCP.py`), it keeps its port and token
6. **On shutdown**, the instance is removed from the registry

### Instance Registry

The registry file is located at:
- **Windows**: `%TEMP%\acro-td-mcp-instances.json`
- **macOS**: `$TMPDIR/acro-td-mcp-instances.json`

The file holds each instance's token, so it's written readable by your user account only.

### MCP Auto-Selection

The MCP server automatically selects the correct TD instance based on:
1. **Working directory match** — If Claude Code runs from a project directory, it connects to the matching TD instance
2. **Fallback** — If no match, uses the first available instance

After that it stays with the instance it picked, tracked by PID. It looks the port and token up again on every request, so it follows that TD if it moves to another port, and never talks to a different TD that later takes the old port. If that TD restarts, the server picks up the same project again. If the project is closed, requests fail with an error rather than switching to another project; reconnect the MCP server to pick again.

### Listing Instances

Use the `td_instances` MCP tool to list all running TD instances:

```json
{
  "cwd": "C:/Software/acro-td-core",
  "selected": { "port": 54200, "project_name": "acro-td-core" },
  "instances": [
    {
      "port": 54200,
      "project_name": "acro-td-core",
      "project_path": "C:/Software/acro-td-core",
      "is_selected": true
    }
  ]
}
```

## Security

`POST /api/exec` runs any Python it's sent, so AcroMCP accepts a request only if all of these hold:

- **It carries the instance's token** as `Authorization: Bearer <token>`. This is the real protection.
- **It comes from this machine** and addresses `localhost`, `127.0.0.1` or `[::1]`. This is defense in depth: the
  Web Server DAT always listens on every network interface, and a request header named `clientAddress` can
  overwrite the address it reports.
- **It has no `Origin` header**, so web pages can't call it. The MCP server never sends one.
- **A POST body is `Content-Type: application/json`.**

The token is random, made fresh each time TouchDesigner starts, and only ever stored in the instance registry. It's
never saved into the `.toe`/`.tox`, and `td_instances` doesn't show it. The MCP server reads it from the registry on
every request, so a TouchDesigner restart needs no MCP restart.

### Getting the token for curl

Read the token for your port from the registry. These snippets keep it in a variable instead of printing it:

```powershell
# PowerShell
$TOKEN = ((Get-Content "$env:TEMP\acro-td-mcp-instances.json" | ConvertFrom-Json).instances |
          Where-Object port -eq 54200).token
curl.exe -H "Authorization: Bearer $TOKEN" http://localhost:54200/
```

```bash
# bash (macOS, or Git Bash on Windows)
TOKEN=$(node -e 'const r=require(require("os").tmpdir()+"/acro-td-mcp-instances.json");
  console.log(r.instances.find(i => i.port === 54200).token)')
curl -H "Authorization: Bearer $TOKEN" http://localhost:54200/
```

## API Endpoints

Every request needs the token (see [Security](#security)). The examples assume `$TOKEN` is set and the instance is on port 54200. Use `127.0.0.1` rather than `localhost`: on Windows `localhost` can resolve to IPv6 first, where TouchDesigner doesn't listen, and from 2025.33060 on the Web Server DAT listens on `127.0.0.1` only.

Replies are compact JSON. A failure has a 4xx or 5xx status and an `error` (see [Error Handling](#error-handling)).

**Undo:** every route that changes TouchDesigner makes one undo step named after its tool, such as `AcroMCP: td_build`.
- A POST body can include `"undo": false` to leave it out of TD's undo history. The live tests use this for their own setup.
- The routes that change things also return a `check` when there's something to report; see [The check after writes](#the-check-after-writes).

| Route | MCP tool | What it does |
|-------|----------|--------------|
| `GET /` | `td_health` | Build, project, frame rate, whether the timeline is playing |
| `POST /api/exec` | `td_execute` | Run Python |
| `GET /api/op` | `td_op` | An operator's summary, parameter details, or an operator type's parameters |
| `GET /api/children` | `td_children` | Operators under a path, with filters |
| `POST /api/par` | `td_set_par` | Set parameters from a map |
| `POST /api/dat` | `td_dat` | Read or edit a DAT |
| `POST /api/view` | `td_view` | An image of any operator |
| `GET /api/view/result` | `td_view` | Collect an image made on later frames |
| `GET /api/values` | `td_values` | Numbers from an operator's output |
| `GET /api/layout` | `td_layout` | A component's children with positions; a clear spot |
| `POST /api/build` | `td_build` | Create, set and wire operators |
| `POST /api/arrange` | `td_arrange` | Tidy a network |
| `GET /api/errors` | `td_errors` | Errors, warnings, script errors, shader compile errors |
| `GET /api/perf` | `td_perf` | Frame time and the slowest operators |
| `GET /api/members` | `td_help` (`live`) | A Python class's members |
| `GET /api/editor` | `td_editor` | What the network editor shows |
| `POST /api/panel/click` | `td_panel_click` | Click a panel |

---

### `GET /` — Health Check

```json
{"status": "ok", "td_version": "099", "td_build": "2025.32820", "saved_build": "2025.32820",
 "project": "AcroCore.toe", "osName": "Windows", "fps_target": 60.0, "fps_now": 59.8,
 "playing": true, "perform_mode": false, "follow": true, "annotate": true,
 "samples_folder": "C:/Program Files/Derivative/TouchDesigner/Samples"}
```

- **`saved_build`:** the build the open project was last saved with.
- **`playing`:** whether the timeline is running. A paused timeline stops feedback, simulations and delayed `run()` calls.
- **`samples_folder`:** where the MCP server looks for TouchDesigner's offline help.
- **`annotate`:** whether `/api/build` makes the annotations it's asked for (the component's `Annotate` toggle).

---

### `POST /api/exec` — Execute Python

**Body:**

| Field | Required | Description |
|-------|----------|-------------|
| `code` | yes | Python source |
| `from_op` | no | The operator the code runs as (default `/`). `me` is it, and `op('relative')` and `parent()` resolve from it; absolute paths and shortcuts like `op.TDResources` go to TouchDesigner's own `op` |
| `undo` | no | `false` to leave the run out of undo history |

**How it runs:**
- The code runs like a notebook cell, in one namespace, so its functions and comprehensions see its own names.
- A lone expression returns its value. For statements, the last line's value comes back when it's an expression.
- `print()` output comes back as `stdout`.

```json
{"result": [0, 3, 6], "type": "list", "stdout": "hi\n"}
```

**Failure:**
- An exception is a `400` with the traceback starting at the code's own lines (`File "<td_execute>", line 2`), plus anything printed before it.
- A `SyntaxError` shows where the error is.

```json
{"success": false, "error": "ZeroDivisionError: division by zero",
 "traceback": "Traceback (most recent call last):\n  File \"<td_execute>\", line 2, in <module>\n    b = a / 0\n...",
 "stdout": "before\n"}
```

A successful run that made operators can include a `check`.

```bash
curl -X POST http://127.0.0.1:54200/api/exec \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"code": "n = 3\n[i * n for i in range(n)]"}'
```

---

### `GET /api/op` — Inspect an Operator or Type

| Param | Description |
|-------|-------------|
| `path` | The operator |
| `pars` | A name pattern (`resolution*`, `tx ty`, `Bands,Exposure`): return those parameters in full instead of the summary |
| `type` | Instead of `path`: an operator type such as `blurTOP` |
| `all` | `true`: every parameter in the summary, not just changed ones |

**The summary** has:
- type, family, comment;
- inputs and outputs;
- the flags that are on, and the node box;
- dock and docked operators;
- a line for its family: a TOP's `res`, a CHOP's channels and rate, point counts, a DAT's rows or characters, a COMP's child count;
- any `errors`, `warnings`, `script_errors` and `compile_errors`;
- `pars`, holding the component's custom parameters and every parameter changed from its default. A parameter driven by something else shows what drives it: `{"expr": "absTime.seconds", "value": 12.5}`, `{"bind": ...}` or `{"export": ...}`.

**With `pars`,** each match has its value, default, label, style, page, menu items (`name (Label)` when they differ), limits, and expression, bind or export.

**With `type`,** the parameters come from a probe operator. It's made once in a component that doesn't cook and removed two frames later; the result is kept, so later calls are free. Without `pars` the reply lists each page's parameter names with defaults; with `pars` it gives details.

A missing operator or parameter is a `404` that names the closest matches.

---

### `GET /api/children` — List Children

| Param | Default | Description |
|-------|---------|-------------|
| `path` | `/` | Parent operator |
| `depth` | `1` | How deep to look |
| `type` | — | A family (`TOP`), a type (`noiseTOP`), or part of one (`glsl`) |
| `name` | — | A TouchDesigner pattern, e.g. `noise*` |
| `tags` | — | Comma-separated tags |
| `wires` | `false` | `true`: each operator's `inputs` (names, or paths in another network; `null` for an open input), listed in signal order |

```json
{"path": "/project1", "children": [{"path": "/project1/src", "type": "noiseTOP"},
 {"path": "/project1/mid", "type": "levelTOP", "inputs": ["src"]}]}
```

---

### `POST /api/par` — Set Parameters

**Body:** `{"path": "/project1/noise1", "pars": {...}}`, set in one undo step. The older `{"path", "name", "value"}` body still works.

**Each value is one of:**
- a constant; a menu takes an item's name or its label, case-insensitively;
- `{"expr": "..."}` or `{"bind": "..."}`;
- `{"reset": true}` (back to its default);
- `{"pulse": true}`;
- `{"unbind": true}`: keep the current value as a constant;
- for a sequence's name, a list of blocks: `"vec": [{"name": "uTime", "valuex": {"expr": "absTime.seconds"}}]` sets the block count and each block's parameters.

```json
{"path": "/project1/noise1", "set": {"period": 3, "type": "harmonic", "amp": {"expr": "0.5", "value": 0.5}}}
```

**When some fail:**
- The rest are still set, and the reply is a `422` naming what was set and what failed.
- A wrong name gets the closest real ones; a bad menu item gets the closest items and the full list.

---

### `POST /api/dat` — Read or Edit a DAT

| Field | Description |
|-------|-------------|
| `path` | The DAT |
| `range` | `[first, last]`, from 1: lines of a text DAT, rows of a table |
| `text` | New text for the whole DAT, or for `range`. A table takes tab-separated rows |
| `find`, `replace` | Replace every occurrence. Finding none is a `404` |

**Reading:** with only `path` and `range` it reads. A text DAT returns `lines`, `range` and `text`, cut at 60,000 characters; a table returns `rows`, `cols`, `range` and `cells`, the first 100 rows by default.

**An edit** returns the new size, `replaced` (for find and replace), and `file` for a synced DAT. It is one undo step: TouchDesigner doesn't record DAT text itself, so the step carries a callback that puts the text back.

**Synced DATs:** for a DAT synced to a file, the file keeps its line endings. TouchDesigner rewrites it with CRLF otherwise; see `test/live/PROBES.md`.

---

### `POST /api/view` and `GET /api/view/result` — See an Operator

| Field | Default | Description |
|-------|---------|-------------|
| `path` | — | Any operator |
| `size` | `medium` | Longest side: `small` 256, `medium` 512, `large` 1024 px. Never larger than a TOP itself |
| `format` | `jpg` for TOPs, `png` for viewers | |
| `delay_frames` | `0` | Frames to wait first |
| `pulse` | — | Parameters to pulse first, as `"/path/op.parname"`; all are checked before any is pulsed |
| `save` | `false` | Write the image to a file and return `file` instead of `data` |

**A TOP with no delay and no pulse comes back in the same request:**
1. The `view_select` TOP in the component scales it.
2. It's read back once.
3. That one readback is checked for blankness and encoded.

**Anything else** (a CHOP, SOP, DAT or panel through the `panel_opviewer` TOP, or any capture after a delay or pulse) returns `202 {"status": "capturing", "id": 7}`:
- Poll `GET /api/view/result?id=7` until it isn't `202`.
- Waits run on the UI clock, so they work while the timeline is paused.
- An OP Viewer takes a varying number of frames to draw, so the capture looks every few frames until the image stops changing.

```json
{"path": "/project1/out1", "type": "nullTOP", "image": [512, 288], "res": [1920, 1080], "format": "jpg",
 "note": "The image is all black.", "data": "<base64>"}
```

**The `note`** appears only for a blank image: all black, one flat colour, or fully transparent.

**Saved images** go to `<temp>/acro-td-mcp/views-<pid>/`. The newest 50 are kept, and folders of TouchDesigners that have exited are removed.

---

### `GET /api/values` — Numbers from an Operator

| Param | Default | Description |
|-------|---------|-------------|
| `path` | — | The operator |
| `grid` | `4` | Cells per side of a TOP's grid, 1 to 16 |
| `compare_to` | — | Another operator of the same family: adds `difference` |

**By family:**
- **TOP:** `res`, `mean` (RGBA), `min` and `max` (RGB), and `grid`, cell averages with the top row first. These come from a copy at most 128 pixels across, mipmapped, so `min` and `max` are of that copy. Plus a `note` when blank.
- **CHOP:** `chans`, `samples`, `rate`, and `channels` (`min`, `max`, `mean`, `last` for the first 32).
- **SOP or POP:** `points`, `prims`, and `bounds` when they aren't empty.
- **DAT:** a table's `rows`, `cols` and `first_rows`; a text DAT's `chars`, `lines` and `start`.
- **COMP:** `children` counted by family.

**`difference`:**
- for TOPs, the mean and largest absolute difference over the grid;
- for CHOPs, each matching channel's change in mean and last value;
- for SOPs and POPs, the change in counts;
- for DATs, `same`.

---

### `GET /api/layout` — Positions, and a Clear Spot

| Param | Description |
|-------|-------------|
| `path` | The component (default `/`) |
| `space` | `width,height`: also return `empty`, the lower-left corner of a clear area that size |

```json
{"path": "/project1", "children": [{"name": "glsl1", "type": "glslTOP", "x": 400, "y": 120, "w": 130, "h": 90},
 {"name": "glsl1_pixel", "type": "textDAT", "x": 400, "y": 0, "w": 130, "h": 90, "dock": "glsl1"}],
 "empty": [0, 260]}
```

Positions are lower-left corners, with y pointing up.

---

### `POST /api/build` — Create, Set and Wire

```json
{"parent": "/project1", "ops": [
  {"name": "noise1", "type": "noiseTOP", "pars": {"period": 4, "type": "Harmonic"}},
  {"name": "level1", "type": "levelTOP", "inputs": ["noise1"], "pars": {"opacity": {"expr": "0.5"}}},
  {"name": "out1", "type": "nullTOP", "inputs": ["level1"]}
]}
```

**Each operator takes:**
- `name`;
- `type` (left out to update an operator that exists);
- `pars`, which takes the same values as `/api/par`;
- `inputs`: names or paths in order. `null` leaves one open, and `[]` disconnects all;
- `at` (`[x, y]`), to place it yourself;
- `comment`.

The body can also take `"arrange": false`, and `annotate`:

```json
"annotate": [{"title": "Source", "body": "Noise, levelled to half.", "ops": ["noise1", "level1"],
              "color": "blue"}]
```

Each entry makes or updates an annotation named `annot_` plus its title, framing `ops` (operators this build makes or ones already in the network; each in one annotation) with room for its title and body. `body` and `color` are optional. `color` is a name from `acromcp_core.FRAME_COLORS` (`blue`, `green`, `amber`, `purple`, `teal`, `red`, `grey`) or `[r, g, b]`, 0 to 1; a new annotation without one takes the first of those colours no other annotation in the network has. With `annotate`, the build's own `ops` can be left out, to frame operators that already exist.

The annotation stores the names it frames (`fetch('acromcp_framed')`), and `/api/arrange` keeps exactly those inside it. If a fitted annotation would cover another annotation or an operator it doesn't frame, its operators are spread out (typically a network arranged first and annotated last), so the whole network is laid out again as a whole-network `/api/arrange` does it, Selects included. The reply lists those annotations under `gathered`, the number of operators laid out under `arranged`, and any Selects made under `selects`.

**Before anything changes,** every name, type (with the closest names for a typo), input and annotated operator is checked. Inputs must be in the same network; bring others in with a Select TOP, CHOP, SOP or DAT.

**An operator that exists** with the same name and type is updated, not duplicated, so running a build again is safe. One with another type is a `409`, as is an annotation title whose name an operator already has.

**Placement:** new operators are laid out as `/api/arrange` does it, each annotation's new operators together inside it, beside whatever existing operator feeds them or in clear space, clear of other operators and annotations. Operators that already existed don't move. Each annotation is then sized around all its operators.

**Reply:** `{"parent", "created", "updated", "annotated", "gathered", "arranged", "selects", "check"}`, each only when there's something to say. With the `Annotate` toggle off, annotations are skipped and `annotate` says so. If a setting or wire fails, the rest is still built and the reply is a `422` that lists the failures and says that running the build again is safe.

**Undo:** the build is one step. Making an annotation ends TouchDesigner's open undo block, so the build opens a spare nested level for each new one (PROBES.md, Annotations).

---

### `POST /api/arrange` — Tidy a Network

**Body:** `{"path": "/project1"}`, or with `"ops": ["a", "b"]` for just those operators. `"selects": false` keeps every wire, so annotation rows can't wrap (below).

**The layout** (`acromcp_core.layout`) keeps wires off operators:
- Wired operators go in columns, left to right in wire order, and a source sits just left of what it feeds.
- A wire that skips columns keeps a lane clear through each column it passes.
- Each operator lines up with the input whose wire is longest, then columns are ordered to cut crossing wires.
- Each operator then picks its place in its column, and each docked row the side of its host it runs to, by testing the wires' curves against every box.
- Docked DATs keep TouchDesigner's order (pixel, info, compute) in a row under their host.
- Separate wired groups stack downward, and unwired operators fill rows underneath.

**Annotations** (`acromcp_core.layout_framed`): for a whole network, each annotation's operators are laid out together inside it and it's resized around them. An annotation `/api/build` made holds the operators it stored. Any other holds what TouchDesigner says is inside it (`enclosedBy`), each operator going to the smallest annotation around it; an annotation inside another that `/api/build` didn't make stays inside. Wires to and from outside keep lanes through the frame, and a frame lines up first with the frame that sends it the most wires.

**Rows** (`layout_framed(pack=True)`): the annotations at the top of a whole network are placed like text, in rows from the top, left to right in the order data flows between them. That order follows wires and also parameters that name an operator in another group (`Par.isOP`, as a Select's does), but not a Feedback operator's, which points back round its loop; groups with no links go last. The rows are the split that best keeps the whole compact and no wider than `PACK_RATIO` (2) times its height. Annotations placed on their own line up at the top of their row and stretch to its height.

A row never breaks where a wire would run back to the next row, so it tries two ways and keeps the one `layout_cost` scores better: each wired group of annotations kept whole and laid out as above (mode `groups`), or each annotation placed on its own (`frames`). The score is the layout's box over the area of what it holds, a penalty past 2:1 wide or 0.75:1 narrow, and `PACK_BACK` (0.25) for each wire over an operator or over an annotation's title and body.

**Selects** (`plan_selects`), unless `"selects": false`: it also lays the annotations out on their own with rows free to wrap (mode `wrap`, where each wire running back from one row to another, or back along a row, costs `PACK_BACK`, and the annotation it feeds is counted wider by a Select). Each such wire becomes a Select of its source in the annotation of what it feeds, one per source and annotation: `select<FAMILY>` named `select_<source>`, its `top`, `chops`, `pop`, `sops` or `selectmat` parameter naming the source, wired into each input the source fed, and added to the annotation's stored list. Only TOP, CHOP, POP, SOP and MAT sources get one, and only when the layout with the Selects, each one counting `PACK_BACK`, scores better than the layout without. With `"selects": false`, a whole network laid out wider than 2:1 gets a `hint` saying what Selects would do.

A whole network keeps its top-left corner. Named operators move to the nearest clear spot, and annotations stay where they are.

**Reply:** `{"path", "arranged", "size", "annotations"}`, `selects` (the names made) or `hint`, and any `check`.

---

### `GET /api/errors` — Errors

| Param | Default | Description |
|-------|---------|-------------|
| `path` | `/` | Where to look |
| `recurse` | `true` | Include everything below |

**Each operator with a problem** lists its `errors`, `warnings` and `script_errors` (Python tracebacks, which `errors()` never shows). A failed shader also gets `compile_errors` from its `_info` DAT.

**A GLSL operator nothing has displayed** has never compiled, so it's cooked first.

**From `/`,** TouchDesigner's own networks (`/sys`, `/ui`, `/local`, `/perform`) are left out.

---

### `GET /api/perf` — Performance

| Param | Default | Description |
|-------|---------|-------------|
| `path` | `/` | Where to look |
| `top` | `10` | How many of the slowest to list, up to 50 |

```json
{"path": "/", "fps_target": 60.0, "fps_now": 59.8, "frame_ms": 16.7, "operators": 305, "cooking": 49,
 "cook_ms": 1.14, "slowest": [{"path": "/project1/blur1", "type": "blurTOP", "cpu_ms": 0.08, "gpu_ms": 0.6}]}
```

**`cooking`** counts the operators that cooked in the last two frames, and `cook_ms` sums their CPU and GPU time.

---

### `GET /api/members` — Python Members

**Query:** `?name=Par`, also `noiseTOP` or `noiseTOP Class`. The reply lists the class's public members, each with `kind` (`method` or `member`) and the first line of its documentation.

---

### `GET /api/editor` — The Network Editor

```json
{"network": "/project1", "x": 120.0, "y": -40.0, "zoom": 1.0, "pane": "pane1",
 "current": "/project1/noise1", "selected": ["/project1/noise1"]}
```

It describes the focused pane if that's a network editor, else the first one. `{"network": null}` means none is open.

---

### `POST /api/panel/click` — Click a Panel

**Body:**
- `path`;
- `u`, `v`: 0 to 1 from the panel's bottom-left;
- optionally `clickCount` (default 1), and `left` (default true), `middle` and `right`.

It's one undo step.

---

### The check after writes

`/api/exec`, `/api/par`, `/api/dat`, `/api/build` and `/api/arrange` add a `check` when there's something to report:

```json
{"check": {"layout": {"/project1": {"overlaps": [["c0", "c1"]], "at_origin": ["c0"], "stray_docks": ["glsl1_pixel"]}},
           "hint": "td_arrange tidies a network",
           "errors": {"/project1/sel": {"errors": ["Error: Not enough sources specified (/project1/sel)"]}}}}
```

**Layout** is judged only for operators the call made or moved. It reports overlaps, operators left at 0,0 beside others, and docked operators more than 200 units from their host.

**Errors** are reported for everything the call touched. New TOPs, CHOPs, SOPs, POPs and DATs are cooked first, so their errors show in the same reply.

### Follow

When the component's `Follow` parameter is on (the default), a write also brings its result into view:
- **Two frames later, on the UI clock,** the first network editor glides to the operators the call made or changed, over `Follow Time` seconds (default 0.5; 0 jumps).
- **Into another network** it cuts rather than glides.
- **It stops** if you pan, zoom or change network.
- **Zoom** never goes above 1 when Follow moves the view.

Nothing is added to the scene. Perform mode and reads never move the view.

## Error Handling

All endpoints return JSON error responses:

- **400** — Bad request: a missing or malformed field, or a failed `/api/exec` run (with `traceback`)
- **401** — Missing or wrong token (see [Security](#security))
- **403** — Not a local request, a `Host` other than localhost, or an `Origin` header
- **404** — Not found: an operator, parameter, capture id or route. A missing operator says where its path stops matching and names the closest children there; a missing parameter names the closest real ones
- **409** — `/api/build` found an operator with that name but another type
- **415** — A POST body that isn't `Content-Type: application/json`
- **422** — Partly done: `/api/build` or `/api/par` made some changes, and the message lists what failed
- **500** — Internal server error (uncaught exception in a handler, with `traceback`)

```json
{"error": "Operator not found: /project1/noise2. /project1 has noise1."}
```

The MCP server turns every one of these into a failed tool call, and fails a request TouchDesigner takes more than 60 seconds to answer (`ACRO_TD_MCP_TIMEOUT_MS` changes it).

## TD Scene Structure

Key operator paths in this project:

| Path | Description |
|------|-------------|
| `/` | Scene root |
| `/AcroCore` | Main project component |
| `/AcroMCP` | AcroMCP API bridge |
| `/AcroCore/AcroComponentCreator` | Component creation tool |
| `/AcroCore/AcroVersionManager` | Central version manager |

Use `GET /api/children?path=/` to discover the full scene structure.

## Implementation Details

- The webserver is a standard TouchDesigner **Web Server DAT**
- POST body arrives in `request['data']` as bytes (decoded to UTF-8 in `_parseBody()`)
- Query parameters are in `request['pars']` as a dict
- Routing is done via a `(method, path)` tuple lookup in `self.routes`; a handler raises `ApiError(status, message)` for an expected failure
- Logic that doesn't need TouchDesigner (code running, layout, tidiness checks, image and value helpers, the registry, access checks) lives in `scripts/acromcp_core.py`, loaded from the synced `acromcp_core` Text DAT and unit tested in `test/py/`
- Two operators in the component serve `/api/view` and `/api/values`: `view_select` (a Select TOP) and `panel_opviewer` (an OP Viewer TOP). Both rest at 4×4 with no source
- `TDJSON.serializeTDData()` serializes `/api/exec` results; anything it can't handle comes back as `repr()`
- The `/api/exec` endpoint has no sandboxing — it executes arbitrary Python in the TD environment
- What TouchDesigner does in the cases this design depends on (undo, errors, timing, images, synced DATs) is written down in `test/live/PROBES.md`
