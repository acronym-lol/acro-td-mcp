# TouchDesigner Patterns & Best Practices

Patterns and traps for building and changing TouchDesigner networks through the MCP tools.

---

## 1. Layout

TouchDesigner networks are visual, and the user reads them. Keep them tidy:

- **Signal flows left to right.** Inputs enter on a node's left edge, outputs leave on its right.
- **`td_build` places what it makes:** just right of whatever feeds it, or in clear space, with docked DATs under
  their host. **`td_arrange`** tidies a whole network, or just named operators, into columns with no overlaps, and
  annotations into rows (section 13).
- **Operators made in Python land at 0,0.** If you create with `td_execute`, find a clear spot with `td_layout`
  (`space: [width, height]`) and set `nodeX`/`nodeY`, or run `td_arrange` afterwards.
- **Moving an operator by script leaves its docked DATs behind.** Move each one in `op.docked` by the same offset, or
  let `td_arrange` do it.
- Every write reports a check: overlaps, operators left at 0,0, docked DATs far from their host, new errors.
- Keep parallel chains level with each other, and give each stage a named Null at its end.

```python
# Placing by hand: the position td_layout(space=[...]) returned
new_op = base.create(noiseTOP, 'noise1')
new_op.nodeX = 400
new_op.nodeY = 0
```

---

## 2. Operator Creation Pattern

Prefer `td_build`: one call creates, sets parameters (values, `{expr}`, `{bind}`), wires and places a group of
operators, as one undo step. It checks everything before changing anything, and re-running it updates rather than
duplicates. A typical loop:

1. `td_op` with `type` (e.g. `noiseTOP`) and `pars` to learn real parameter names and menu items.
2. `td_build` the operators.
3. Read the reply's check, then look with `td_view` or measure with `td_values`.

The same in Python, when you need it:

```python
base = op('/some/component')
new_op = base.create(noiseTOP, 'noise1')
new_op.par.resolutionw = 1920
new_op.par.resolutionh = 1080
source.outputConnectors[0].connect(new_op.inputConnectors[0])
```

- Connections use `outputConnectors[i]` and `inputConnectors[i]`, counted from 0.
- Operator type names (`noiseTOP`, `nullCHOP`, `textDAT`) are globals in TD's Python.
- **A Button or Slider COMP whose name doesn't end in a digit gets a `1` added** (`play` becomes `play1`). Use the
  operator `create()` returns, or name it with a digit at the end.

---

## 3. Pattern Matching (Wildcards)

| Pattern | Meaning | Example |
|---------|---------|---------|
| `*` | Any run of characters | `geo*` matches `geo1`, `geo_sphere`, `geometry` |
| `?` | Exactly one character | `light?` matches `light1`, `lightA` |

**Where wildcards work:**

- **Render TOP**: `geometry`, `camera` and `lights` accept patterns to match several operators.
- **Select operators**: `selectTOP`, `selectCHOP`, `selectSOP`, `selectDAT` take patterns in their source parameter.
- **`findChildren()`**: the `name` argument takes glob patterns.

```python
matches = base.findChildren(name='particle*')
```

---

## 4. Null Operators as Intermediaries

Null operators pass data through unchanged. Every family has one: `nullTOP`, `nullCHOP`, `nullSOP`, `nullPOP`,
`nullDAT`, `nullMAT`, `nullCOMP`.

### Output points

End every chain with a named null. Other operators reference the null rather than the middle of a chain, so you can
change everything upstream without breaking them.

```python
output = base.create(nullTOP, 'final_output')
last_in_chain.outputConnectors[0].connect(output.inputConnectors[0])
```

### Breakpoints for debugging

Insert a null to inspect intermediate values without disturbing the chain, then read it with `td_values`.

```python
debug_null = base.create(nullCHOP, 'debug_after_filter')
filter_chop.outputConnectors[0].connect(debug_null.inputConnectors[0])
debug_null.outputConnectors[0].connect(next_op.inputConnectors[0])
```

---

## 5. Relative vs Absolute Paths

```python
# Absolute paths: full path from root
op('/project1/myComponent')

# Relative paths: from the operator's own network
op('noise1')                     # sibling in the same COMP
op('../otherComp/noise1')        # up one level, into another COMP
op('./child/noise1')             # into a child

# Special references
parent()                         # the COMP this operator is in
parent(2)                        # two levels up
parent.Rig                       # the nearest parent whose Parent Shortcut is 'Rig'
op.MYCOMP                        # a COMP whose Global OP Shortcut is 'MYCOMP'
me                               # the current operator
root                             # scene root (/)
```

**Guidelines:**

- **Inside reusable components**, use relative paths, so the component still works when copied or moved.
- **Across component boundaries**, prefer shortcuts: `parent.Name` (set Parent Shortcut on the COMP) survives a
  change of nesting depth that breaks `../../x`, and `op.NAME` (Global OP Shortcut) reaches a well-known component
  from anywhere.
- In `td_execute`, `me` is `from_op` (default `/`), and relative `op()` and `parent()` resolve from it.

---

## 6. Debugging

### Finding errors

`td_errors` reports errors, warnings, script errors and shader compile errors at a path and below. These are three
separate lists in TouchDesigner, and a clean `errors()` alone proves nothing:

| Problem | Where it shows |
|---------|----------------|
| Missing operator reference, bad expression | `errors()` on the operator, red in the editor |
| A Python callback raised (DAT Execute, CHOP Execute, extension) | `scriptErrors()`: not an error or a warning |
| A GLSL shader failed to compile | `warnings()`, details in its `<name>_info` DAT |
| A Text DAT's `run()` raised | Only the textport |

- **`errors()` and `warnings()` describe the last cook.** A fixed operator keeps its old error until it cooks again:
  make it cook (`td_values` or `td_view` on it) before trusting the result.
- **Script errors stay until cleared** (`clearScriptErrors()`), even after the code is fixed.
- **An operator nothing reads never cooks,** so it can't show its error. `td_errors` cooks GLSL operators that have
  never cooked.

### Checking TOPs

- **Don't trust a thumbnail or a glance.** `td_view` shows the image and says when it's black, one flat colour, or
  transparent; `td_values` gives the mean, range and a grid of colours, and `compare_to` diffs two TOPs.
- Numbers settle questions a picture can't: an 8-bit TOP clamps to 0..1, and a saturated image looks the same at
  1.0 and 50.0.

---

## 7. Feedback TOP Pattern

A Feedback TOP outputs the previous frame of the TOP named in its `top` parameter, so an image can build up over
time.

```python
feedback = base.create(feedbackTOP, 'feedback1')
decay = base.create(levelTOP, 'decay1')
comp = base.create(compositeTOP, 'comp1')

# feedback -> decay -> composite, with the new image as the composite's other input
feedback.outputConnectors[0].connect(decay.inputConnectors[0])
decay.par.opacity = 0.95                 # fade the old frame a little each time
input_top.outputConnectors[0].connect(comp.inputConnectors[0])
decay.outputConnectors[0].connect(comp.inputConnectors[1])
comp.par.operand = 'maximum'             # the default, 'multiply', turns trails black

feedback.par.top = comp                  # close the loop: the Target TOP
feedback.inputConnectors[0].connect(input_top)   # passed through while reset is on
```

- **Choose the Composite TOP's `operand`.** It defaults to `multiply`. `maximum` keeps the brighter of new and old;
  `add` brightens until it clips; `over` puts input 0 on top, so an opaque new image hides the trail completely.
- Use a float format (`rgba16float`) for long trails: 8-bit fades get stuck at low values.
- Pulse `feedback.par.resetpulse` to clear it.
- A GLSL TOP in the loop can do cellular automata, wave simulation or painting.

---

## 8. Data Saving Patterns

### TOP to image file

```python
top.save('output.png')       # .png, .jpg, .tif, .exr ...
top.save(f'frame_{me.time.frame:04d}.png')
```

### Movie recording

```python
recorder = base.create(moviefileoutTOP, 'recorder1')
recorder.par.file = 'output.mov'
source.outputConnectors[0].connect(recorder.inputConnectors[0])
recorder.par.record = True   # start recording
# recorder.par.record = False  # stop recording
```

**With Realtime on, a recording judders:** when a frame runs late, TD skips ahead to keep time, and the movie gets
the jump. For a clean render, turn Realtime off (`project.realTime = False`) so every frame is drawn, then turn it
back on.

### CHOP to file

```python
fileout = base.create(fileoutCHOP, 'save1')
fileout.par.file = 'data.clip'   # .clip, .chan, .bclip
source.outputConnectors[0].connect(fileout.inputConnectors[0])
```

### DAT to file

```python
dat.save('output.csv')          # or .txt, .json
fileout = base.create(fileoutDAT, 'export1')   # for continuous export
```

### SOP to file

```python
sop.save('output.obj')          # or .bgeo
```

---

## 9. Common Anti-Patterns

| Anti-Pattern | Problem | Fix |
|-------------|---------|-----|
| Creating operators with Python and not placing them | Nodes pile up at 0,0 | `td_build`, or `td_arrange` afterwards |
| Long chains without nulls | Hard to debug or tap into | Named nulls at each stage |
| Absolute paths inside reusable components | Breaks when moved or copied | Relative paths, `parent()`, parent shortcuts |
| Forgetting render flags, or the default `torus1` | Empty render, or an extra torus | Flag your SOP or POP; turn `torus1`'s flags off (`td_guide` topic `rendering`) |
| SOPs outside a Geometry COMP | Can't be rendered | Create them inside a `geometryCOMP` |
| Calling AcroMCP over HTTP from `td_execute` | Deadlock: the server is busy with your request | Never call back into AcroMCP from executed code |
| Destroying or reloading the COMP that hosts the server (`/AcroMCP`) from a request | The request never finishes | Leave it alone; restart TD instead |
| Creating and destroying an operator in the same frame | Can crash TouchDesigner | Reuse it, or destroy it on a later frame with `run()` |

---

## 10. Frame-Sensitive Operations

Some operations need one or more frames to pass.

### Operator creation and destruction

**Never create and destroy an operator in the same frame:** it can crash TouchDesigner. For temporary operators:

- **Preferred:** keep a persistent operator and reuse it.
- **Otherwise:** destroy it on a later frame. `delayRef=op('/ui')` times the delay on the UI clock, which keeps
  running while the timeline is paused; without it, nothing fires until play resumes.

```python
temp = base.create(opviewerTOP)
temp.par.opviewer = target.path
# temp.destroy() here would be in the same frame as create(): never
run("op(args[0]).destroy() if op(args[0]) else None", temp.path, delayFrames=2, delayRef=op('/ui'))
```

### OP Viewer TOP rendering

An OP Viewer TOP needs at least a frame after its `opviewer` parameter is set before the image is right, and often
more. `cook(force=True)` isn't enough. `td_view` handles this for you.

### Time doesn't pass inside one call

`cook(force=True)` cooks the operator now but doesn't advance time: a feedback loop doesn't accumulate within one
`td_execute`. Anything that needs frames to pass needs separate calls, or `run(..., delayFrames=N)`.

### TOP resolution changes

After changing a TOP's resolution parameters, the new size may only show on the next frame.

---

## 11. Execute DATs

Callback DATs fire only when they know what to watch **and** the callback's toggle is on:

| DAT | Watches (empty by default unless noted) | Callback toggles |
|-----|------------------------------------------|------------------|
| `chopexecuteDAT` | `chop` | `offtoon`, `whileon`, `ontooff`, `whileoff`, `valuechange` (on) |
| `datexecuteDAT` | `dat` | `tablechange` (on), `rowchange`, `colchange`, `cellchange`, `sizechange` |
| `parameterexecuteDAT` | `op` **and** `pars` (a pattern, e.g. `*`) | `valuechange` (on), `expressionchange`, ... |
| `panelexecuteDAT` | `panels` (default `..`, its own COMP) and `panelvalue` (default `select`) | `offtoon` (on), `ontooff`, ... |
| `opexecuteDAT` | `op` | `precook`, `postcook`, `namechange`, ... (all off) |
| `executeDAT` | nothing | `start`, `create`, `framestart`, `frameend`, ... (all off) |

```python
ce = base.create(chopexecuteDAT, 'lfo_exec')
ce.par.chop = 'lfo1'          # until this is set, nothing fires
ce.par.offtoon = True         # and the callback's toggle
```

- A callback that raises is a **script error**, not an error: `td_errors` shows it, `errors()` doesn't.
- Edit the callbacks with `td_dat` on the DAT itself.

---

## 12. Extensions

An extension is a Python class on a COMP (Extensions page): `ext0object` holds the Python that makes it, e.g.
`op('./MyExt').module.MyExt(me)`, and `ext0promote` makes its UpperCase members reachable on the COMP itself.

- **`ext0object` must stay in constant mode.** It is Python source that TD evaluates; in expression mode it breaks.
- **Editing the extension's DAT re-runs `__init__`** (also when its synced `.py` file changes). Keep `__init__` cheap
  and free of side effects: never create operators there. Reference operators that already exist:

```python
# BAD: runs again on every edit
def __init__(self, ownerComp):
    self.helper = ownerComp.create(nullTOP, 'helper')

# GOOD: build the structure once (td_build), then just reference it
def __init__(self, ownerComp):
    self.helper = ownerComp.op('helper')
```

- Calling `appendFloat()` and the other `append*()` methods again **replaces** a custom parameter of that name, and
  resets its value. Check `hasattr(comp.par, 'Name')` first if `__init__` builds parameters.
- More in `td_guide` topic `python`.

---

## 13. Annotations

Notes about a network go in annotations: framed boxes with a title and body text, readable in the editor at any
zoom. Don't write README or notes text DATs; detail that belongs with the code goes in comments in the shader or
script.

**Frame each functional group as you build it**, with `td_build`'s `annotate`:

```
td_build(parent="/project1/fluid", ops=[...], annotate=[
  {title: "Pressure solve", body: "Jacobi iterations on the divergence. Passes sets how many.",
   ops: ["divergence", "pressure", "p_fb"]},
  {title: "Display", ops: ["shade", "out1"]}])
```

- **Title:** two or three words for what the group does ("Velocity", "Dye advect", "Display").
- **Body:** optional; a sentence or two on what it does and which parameters to touch. Leave it out when the title says it.
- **Colour:** one per kind of work, the same for groups that do the same kind (both simulation stages `blue`, the
  output `green`): `blue`, `green`, `amber`, `purple`, `teal`, `red` or `grey`. Left out, each new annotation takes
  the next colour not used in the network.
- **One group per stage** of the signal flow, three to eight operators each. Every operator in one group at most.
- **An operator that feeds several groups** (a G-buffer, a clock, the Select that brings the input in) gets a group
  of its own, or none: inside one group, its wires to the others have to cross that group. Or each group takes it
  through its own Select, which costs next to nothing.
- **When the network is built, `td_arrange` it.** Annotations go in rows like text, no wider than about 2:1, each
  group's operators inside it. A long chain of groups stays in one row, because wrapping it would run wires back
  across the rows; the reply then says what `selects: true` would do. With it, a Select of the source stands in for
  each such wire, inside the group it feeds, and the rows wrap. It only adds Selects when the result is tidier.
- **To frame operators that already exist,** leave out `ops`: `td_build(parent=..., annotate=[...])`. If they're
  spread out, they're gathered together into clear space, and the reply lists them under `gathered`.
- A re-run with the same title updates the annotation (it's named `annot_<title>`). `td_arrange` keeps each
  annotation's operators inside it, exactly the ones `td_build` gave it.
- If the reply says annotations were skipped, the user has turned them off: don't make them another way.

Annotations are `annotateCOMP`s. Their text is in the custom parameters `Titletext` and `Bodytext` (read and set them
with `td_op` and `td_set_par`), and the colour in `Backcolorr/g/b`. Dragging one in the editor drags the operators
inside it; moving one by script doesn't. Making one in Python ends the open undo block, so a `td_execute` that makes
annotations becomes several undo steps: use `td_build`.

---

## 14. Performance

- **Nothing cooks unless something pulls it:** a wire to something that cooks, a parameter reference, an export, an
  output device, or a viewer that's on screen. A CHOP with no output wire and nothing reading it doesn't cook, so its
  values go stale; turning its viewer flag on only helps while that network is visible.
- **Simple Python expressions are cheap.** TD evaluates common expressions such as `op('lfo1')['chan1']` or
  `parent().par.Speed * 2` in its own optimized engine and caches the results, so don't replace them with exports
  for speed.
- **Null CHOP `cooktype`:** `selective` cooks downstream only when the chosen things (values, names, range) change;
  useful after a noisy input whose result rarely changes. The Null TOP has no such setting.
- Lower the resolution of intermediate TOPs; full size is usually only needed at the end.
- Bypass operators you don't need right now rather than deleting them.
- **Measure:** `td_perf` lists the operators under a path that cook, slowest first, with CPU and GPU time. In TD,
  the Perform CHOP and the Performance Monitor do the same.

### Python performance traps

- **Worker threads must not touch TouchDesigner at all**: no `op()`, no parameters, not even reading. Do the work in
  the thread with plain Python, put the result on a `queue.Queue`, and read the queue from the main thread (an
  Execute DAT's `onFrameStart`).
- **Changing a stored object in place doesn't tell anyone.** `comp.fetch('data')['x'] = 1` updates the dict, but
  expressions and operators that read it aren't told to recook. Call `comp.store('data', d)` after changing it.
