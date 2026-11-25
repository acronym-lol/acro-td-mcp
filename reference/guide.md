# TouchDesigner Guide

## Your Prior Knowledge Is Unreliable

TouchDesigner's Python API and parameter names are unusual, and what you remember about them is often wrong (so
were earlier versions of these guides). So:

- **Learn the real names before you set them:** `td_op` with `type` (e.g. `noiseTOP`) lists a type's parameters, and
  `pars` gives their menu items. A wrong name in `td_set_par` or `td_build` fails and lists the closest real ones.
- **Look before you build:** `td_children`, `td_layout`, `td_editor`.
- **Check after you change something:** read the write's `check`, then look (`td_view`) or measure (`td_values`).
  A clean `errors()` proves little: `td_errors` also reads warnings, script errors and shader logs.

## Topics

`td_guide(topic=...)` for more:

- `operators`: families, defaults that bite, conversions, every type name
- `chops`: channel sources and processing, the Timer CHOP, exports, CHOP traps
- `python`: TD's Python API, the cook model, `run()`, threads, storage, custom parameters, extensions
- `ui`: panel COMPs, panel values, checking a UI with `td_view` and `td_panel_click`
- `patterns`: layout, debugging, Execute DATs, feedback, saving, performance traps
- `rendering`: 3D scenes, cameras, lights, materials, instancing
- `glsl`: GLSL TOP, MAT and POP: what TD declares, uniforms, compile errors
- `pops`: GPU points and particles
- `networking`: OSC, MIDI, DMX, serial, UDP/TCP, WebSockets, NDI
- `audio`: audio CHOPs, spectrum analysis, synthesis

## MCP Tools

| Tool | Purpose | Key params |
|------|---------|------------|
| `td_health` | Build, project, frame rate, whether the timeline is playing | |
| `td_instances` | Running TouchDesigners, and which one this server uses | |
| `td_execute` | Run Python; returns the last line's value if it's an expression | `code`, `from_op?` |
| `td_op` | An operator: wires, flags, problems, parameters changed from default. Or a type's parameters | `path` or `type`, `pars?`, `all?` |
| `td_children` | Operators under a path | `path?`, `depth?`, `type?`, `name?`, `tags?`, `wires?` |
| `td_set_par` | Set parameters, as one undo step | `path`, `pars` |
| `td_dat` | Read a DAT, or replace its text or a range, or find and replace | `path`, `range?`, `text?`, `find?`, `replace?` |
| `td_build` | Create, set, wire and place a group of operators, framed by annotations | `parent`, `ops`, `annotate?` |
| `td_arrange` | Tidy a network, or just some operators in it; annotations keep their groups, in rows, with Selects where wires would run back | `path`, `ops?`, `selects?` (false keeps wires) |
| `td_layout` | Children with positions and sizes; `space` finds a clear spot | `path?`, `space?` |
| `td_view` | See any operator: a TOP's image, or another operator's viewer | `path`, `size?`, `delay_frames?`, `pulse?` |
| `td_values` | Numbers: a TOP's mean, range and colour grid; CHOP stats; point counts; DAT rows | `path`, `grid?`, `compare_to?` |
| `td_panel_click` | Click a panel COMP at u,v | `path`, `u`, `v`, `clicks?`, `button?` |
| `td_editor` | What the user's network editor shows, and what's selected | |
| `td_errors` | Errors, warnings, script errors and shader compile logs | `path?`, `recurse?` |
| `td_perf` | Frame rate and time, and the slowest operators | `path?`, `top?` |
| `td_guide` | These guides | `topic?` |
| `td_help` | The official page for an operator or class; `live` lists a class's Python members | `query`, `section?`, `live?` |

## Common Workflows

### Exploring the scene

```
1. td_health                                  -> TD is running; is the timeline playing?
2. td_children(path="/")                      -> top-level structure
3. td_children(path="/project1", depth=2, type="TOP")
4. td_op(path="/project1/noise1")             -> what's been changed, wires, problems
5. td_editor                                  -> what the user is looking at
```

### Building

```
1. td_op(type="noiseTOP", pars="resolution* type")      -> real names and menu items
2. td_build(parent="/project1", ops=[
     {name: "noise1", type: "noiseTOP", pars: {resolutionw: 512, resolutionh: 512}},
     {name: "level1", type: "levelTOP", inputs: ["noise1"], pars: {opacity: 0.5}},
     {name: "out1", type: "nullTOP", inputs: ["level1"]}],
   annotate=[{title: "Source", body: "Noise, levelled to half.", ops: ["noise1", "level1", "out1"]}])
3. Read the reply's check: overlaps, new errors
4. td_view(path="/project1/out1") or td_values(path="/project1/out1")
```

`td_build` checks everything before changing anything, places the new operators tidily, and updates an operator
that already exists with that name, so running it again is safe. `td_arrange` tidies afterwards. Frame each
functional group with `annotate`: notes go there, not in text DATs (patterns, section 13).

### Setting parameters

```
td_set_par(path="/project1/noise1", pars={
  "period": 2,                                  # a value
  "type": "simplex3d",                          # a menu takes an item's name or label
  "amp": {"expr": "absTime.seconds % 1"},       # an expression
  "tx": {"bind": "parent().par.Offset"},        # a bind
  "seed": {"reset": true}})                     # back to default
td_set_par(path="/project1/glsl1", pars={"vec": [{"name": "uTime", "valuex": {"expr": "absTime.seconds"}}]})
```

A sequence (like the GLSL TOP's `vec`) takes a list of blocks and sets the block count. `{pulse: true}` presses a
pulse parameter.

### Editing a script or shader

`td_dat` reads and edits any DAT: a callbacks DAT, an extension, a GLSL TOP's `<name>_pixel`. `find`/`replace`
changes every match; `text` with `range` replaces lines. A DAT synced to a file keeps the file's line endings.
Editing an extension's DAT re-runs its `__init__`. After a shader edit, run `td_errors` on the GLSL operator.

### Checking your work

- `td_view` for a picture; it says when the image is black, one flat colour or transparent.
- `td_values` for numbers: often more reliable than a picture. `compare_to` diffs two operators.
- `td_errors` after any change; `td_perf` when the frame rate drops.

## Python in td_execute

- The code runs like a notebook cell: one namespace, and the last line's value comes back if it's an expression.
  `print()` comes back as stdout. An exception fails the call with its traceback.
- `me` is `from_op` (default `/`), and relative `op()` and `parent()` resolve from it.
- Each call is one undo step.
- **Time doesn't advance inside a call.** Anything that needs frames to pass needs another call, or
  `run(..., delayFrames=N, delayRef=op('/ui'))` (the `/ui` clock keeps going while the timeline is paused).

```python
# Find operators
op('/project1/noise1')     # by absolute path
op('noise1')               # relative to me
op.SHORTCUT                # a COMP's Global OP Shortcut
parent()                   # the COMP me is in
me                         # the current operator (from_op in td_execute)

# Create, place and connect
base = op('/project1')
n = base.create(constantTOP, 'const1')
n.nodeX, n.nodeY = 400, 0  # made in Python, it lands at 0,0 otherwise
n.outputConnectors[0].connect(op('/project1/null1').inputConnectors[0])

# Parameters
p = n.par.colorr           # a Par object
p.eval()                   # the current value, whatever the mode
p.val                      # the constant-mode value only; setting it switches to constant mode
p.expr = 'absTime.seconds % 1'   # setting it switches to expression mode
p.bindExpr = "op('/project1/ctrl').par.Level"
p.mode                     # ParMode.CONSTANT, EXPRESSION, EXPORT or BIND
p.default

# Children
base.findChildren(maxDepth=1)
base.findChildren(type=TOP, name='noise*')
base.findChildren(tags=['version_tracking'])
```

## Operator Families

| Family | Purpose | Common Operators |
|--------|---------|-----------------|
| **TOP** | Images/video | `constantTOP`, `nullTOP`, `selectTOP`, `switchTOP`, `compositeTOP`, `moviefileinTOP`, `renderTOP` |
| **CHOP** | Channels/data | `constantCHOP`, `nullCHOP`, `filterCHOP`, `selectCHOP`, `mathCHOP`, `noiseCHOP`, `timerCHOP` |
| **SOP** | 3D geometry | `sphereSOP`, `boxSOP`, `gridSOP`, `nullSOP`, `transformSOP`, `mergeSOP` |
| **POP** | GPU points/particles | `particlePOP`, `gridPOP`, `spherePOP`, `noisePOP`, `transformPOP`, `nullPOP` |
| **DAT** | Text/tables | `textDAT`, `tableDAT`, `selectDAT`, `nullDAT`, `webclientDAT`, `oscinDAT` |
| **COMP** | Containers | `baseCOMP`, `containerCOMP`, `geometryCOMP`, `cameraCOMP`, `lightCOMP` |
| **MAT** | Materials | `pbrMAT`, `phongMAT`, `constantMAT`, `glslMAT` |

## Conventions in This Project

- **Public methods**: UpperCamelCase (e.g., `SaveTox()`, `CreateComponent()`)
- **Private methods**: `_camelCase` (e.g., `_ensureComponentPage()`)
- **Pulse handlers**: `pulse_Parametername` (e.g., `pulse_Checkforupdates`)
- **Custom parameters**: capitalized first letter (e.g., `Fadetime`, `Externaltoxpath`)
- **Built-in parameters**: lowercase (e.g., `tx`, `display`, `externaltox`)
- **Synced extensions**: extension DATs sync to `.py` files, and TD reloads them when the file changes.
- **Tag discovery**: `root.findChildren(tags=['my_tag'])`
