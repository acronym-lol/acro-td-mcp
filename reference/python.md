# TouchDesigner Python Reference

TD's Python API: the parts agents most often get wrong. `td_help` with `live: true` lists any class's members from
the running TouchDesigner (e.g. `td_help(query="Par", live=true)`).

---

## Finding Operators

```python
op('/project1/noise1')          # absolute path; None if it doesn't exist
op('noise1')                    # relative to me
op('/project1').op('noise1')    # relative to another COMP
op.MYCOMP                       # a COMP's Global OP Shortcut
parent()                        # the COMP me is in; parent(2) is two up
parent.Rig                      # the nearest parent with Parent Shortcut 'Rig'
ops('/project1/noise*')         # a list, by pattern
op('/project1').findChildren(type=TOP, name='noise*', maxDepth=1)
op('/project1').findChildren(tags=['my_tag'])
```

- **`parent` alone is not the parent.** It's the shortcut object: `parent.create(...)` raises AttributeError. Call
  it: `parent().create(...)`.
- `op()` returns `None` for a missing path; check before using the result.
- In `td_execute`, `me` is `from_op` (default `/`), and relative paths resolve from it.

---

## Parameters

```python
p = op('/project1/noise1').par.period    # a Par object
p.eval()                 # the current value, whatever the mode: use this to read
p.val                    # the constant-mode value only
op('/project1/noise1').par.period = 2    # same as p.val = 2
p.expr = 'absTime.seconds % 4'           # switches to expression mode
p.bindExpr = "op('/project1/ctrl').par.Period"   # bind (two-way) to another parameter
p.mode                   # ParMode.CONSTANT, EXPRESSION, EXPORT or BIND
p.default, p.label, p.style, p.isMenu
p.menuNames, p.menuLabels                # a menu takes a name: par.type = 'simplex3d'
op('/project1/feedback1').par.resetpulse.pulse()   # press a pulse
op('/project1/noise1').pars('resolution*')         # several, by pattern
```

- **Assigning a value replaces an expression.** `par = 5` (or `.val = 5`) switches the parameter to constant mode.
  Setting `.expr` switches it to expression mode.
- **Read with `.eval()`.** `.val` is only the constant-mode value, stale for a parameter driven by an expression.
- **Names are the short internal ones** (`resolutionw`, `tx`), not labels. `td_op` with `type` lists them.
- A parameter expression is Python run in the operator's context: `me` is that operator.

---

## Custom Parameters

Only COMPs have custom parameters.

```python
comp = op('/project1/controller')
page = comp.appendCustomPage('Controls')
page.appendFloat('Speed', label='Speed')
page.appendToggle('Active')
page.appendMenu('Mode')
comp.par.Mode.menuNames = ['calm', 'busy']
comp.par.Mode.menuLabels = ['Calm', 'Busy']
comp.par.Speed.default = 1
comp.par.Speed.normMin, comp.par.Speed.normMax = 0, 10
```

- **Names:** an uppercase letter, then only lowercase letters and digits. `Speed` and `Speed2` work; `speed`,
  `SpeedX` and `Speed_two` raise an error.
- **`append*()` replaces** a parameter that already exists with that name, with a fresh one: its value is reset.
  Code that builds parameters (an extension's `__init__`, say) should check `hasattr(comp.par, 'Speed')` first.
- A COMP's custom parameters: `comp.customPars`, `comp.customPages`.

### Sequences

A sequence is a repeating block of parameters, such as the GLSL TOP's `vec` (`vec0name`, `vec0valuex`, `vec1name`,
...) or the Constant CHOP's `const`.

```python
glsl = op('/project1/glsl1')
glsl.seq.vec.numBlocks            # how many blocks
glsl.seq.vec.numBlocks = 3        # add blocks; then vec2name exists
glsl.seq.vec.blocks[2].par.name   # a block's parameters, named without the prefix
```

`td_set_par` and `td_build` take a sequence as a list of blocks and set the count for you:
`vec: [{name: "uTime", valuex: {expr: "absTime.seconds"}}]`.

---

## The Cook Model and Time

- **TD pulls.** An operator cooks only when something asks for its data (a wire to something that cooks, a reference,
  an export, a visible viewer, an output device) and something it depends on changed.
- **`cook(force=True)` cooks now but doesn't advance time.** Inside one `td_execute` call the frame never changes, so
  a feedback loop doesn't build up and a Timer CHOP doesn't move.
- `absTime.frame` and `absTime.seconds` count since TD started; `me.time.frame` is the component's timeline frame.
- **`run()` defers code:**

```python
run("op(args[0]).par.reset.pulse()", '/project1/timer1', delayFrames=2, delayRef=op('/ui'))
run(lambda: debug('later'), delayMilliSeconds=500)
```

- **`delayFrames` counts the timeline's frames by default, so it waits forever while the timeline is paused.** Add
  `delayRef=op('/ui')`: the UI clock always runs. `td_health` says whether the timeline is playing.
- A string run by `run()` gets the extra arguments as `args`.

---

## Threads

**A worker thread must not touch TouchDesigner at all:** no `op()`, no parameters, no reading values. TD's objects
are only safe on the main thread. Do the slow work (network, files, computation) in the thread with plain Python,
hand the result back through a `queue.Queue`, and read the queue on the main thread, for example in an Execute DAT's
`onFrameStart` (turn its `framestart` toggle on).

---

## Storage

```python
comp.store('settings', {'level': 1})
comp.fetch('settings', {})            # a default if missing; searches parents unless search=False
comp.unstore('settings')
```

- Storage is saved with the `.toe` and `.tox`.
- **Changing a stored object in place doesn't tell anyone.** `comp.fetch('settings')['level'] = 2` changes the dict,
  but expressions and operators that read it aren't told to recook. `store()` it again after a change.

---

## Extensions

An extension is a Python class attached to a COMP on its Extensions page:

```python
comp = op('/project1/controller')
comp.par.ext0object = "op('./ControllerExt').module.ControllerExt(me)"   # constant mode: it's Python source
comp.par.ext0promote = True       # UpperCase members become comp.Member
comp.par.reinitextensions.pulse()
comp.ext.ControllerExt            # the instance, promoted or not
```

- **`ext0object` stays in constant mode.** TD evaluates its text as Python; in expression mode it breaks.
- **Editing the extension's DAT re-runs `__init__`**, also when its synced `.py` file changes on disk. Keep
  `__init__` free of side effects: don't create operators there, reference ones that exist.
- Only UpperCase members are promoted; `_private` and lowercase ones stay on `comp.ext.Name`.
- If `__init__` raises, `comp.ext.Name` is missing: check `td_errors`, which reports script errors.

---

## More Traps

- **Never create and destroy an operator in the same frame:** it can crash TouchDesigner. Destroy on a later frame
  with `run(..., delayFrames=2, delayRef=op('/ui'))`.
- **Operators made in Python land at 0,0.** Set `nodeX`/`nodeY`, or use `td_build`, which places them.
- **`create()` may change the name.** A taken name gets a number, and a Button or Slider COMP whose name doesn't end in
  a digit gets a `1`. Use the operator `create()` returns.
- **Script errors persist** until `clearScriptErrors()`, even after the code is fixed.
- **Prefer `debug()` to `print()`** in callbacks and extensions: it adds the operator and line.
- **Don't call AcroMCP over HTTP from `td_execute`**, and don't destroy or reload `/AcroMCP` from a request: the
  request never finishes.
