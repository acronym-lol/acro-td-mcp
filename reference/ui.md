# Building UIs with Panel COMPs

Panel COMPs draw an interface: `containerCOMP` holds and lays out others, and the controls are `buttonCOMP`,
`sliderCOMP`, `textCOMP`, `fieldCOMP`, `listCOMP`, `tableCOMP` and `widgetCOMP`. A `windowCOMP` shows a panel in a
window of its own.

Snippets assume `base` is the COMP you're building in, e.g. `base = op('/project1')`.

---

## Layout

```python
ui = base.create(containerCOMP, 'ui')
ui.par.w = 400                 # size in pixels
ui.par.h = 300
ui.par.align = 'verttb'        # lay children out top to bottom
ui.par.spacing = 4
ui.par.bgalpha = 1             # the background is transparent by default (bgalpha 0)
ui.par.bgcolorr, ui.par.bgcolorg, ui.par.bgcolorb = 0.1, 0.1, 0.12
```

- A panel shows the panel COMPs **inside** it. `x` and `y` place a child in pixels from its parent's bottom-left.
- `align`: `none` (use each child's `x`/`y`), `horizlr`, `horizrl`, `verttb`, `vertbt`, `gridrows`, `gridcols`, or
  `nodes` (follow their order in the network). Children sort by `alignorder`.
- A child that extends past its parent's `w`/`h` is cut off.
- `top` puts a TOP's image in the background (`topfill` sets how it fits).

---

## Buttons

```python
b = ui.create(buttonCOMP, 'play1')
b.par.label = 'Play'
b.par.buttontype = 'toggledown'   # default 'momentary'
```

- **Name it with a digit at the end.** A Button or Slider COMP whose name doesn't end in a digit gets a `1` added
  (`play` becomes `play1`).
- `buttontype`: `momentary`, `momentaryup`, `toggledown`, `toggleup`, `radiodown`, `radioup`, `exclusivedown`,
  `exclusiveup` and a few more. Radio and exclusive buttons group with others under the same parent.
- The value is the parameter `value0`, and the panel value `panel.state`.

## Sliders

```python
s = ui.create(sliderCOMP, 'level1')
s.par.slidertype = 'slideru'      # 'slideru' horizontal, 'sliderv' vertical, 'slideruv' 2D
s.par.valuerange0l = 0            # what the ends of the slider mean
s.par.valuerange0h = 10
```

The value is `value0` (and `value1` for a 2D slider), within `valuerange0l`..`valuerange0h`; the panel values `u`
and `v` are 0 to 1.

## Text

```python
t = ui.create(textCOMP, 'notes')
t.par.type = 'multiline'          # default 'string' is one line
t.par.wordwrap = True             # only wraps in multiline
t.par.editmode = 'editable'       # default 'locked': view only
```

- **`wordwrap` needs `type` `multiline`.** In `string` mode, lines are joined into one.
- In constant mode, `\n` in the `text` parameter is two literal characters. For line breaks, use expression mode or
  set the text from Python.
- `type` also offers `float`, `integer` and `password` formatting.

---

## Reacting to the UI

Read values directly:

```python
op('/project1/ui/play1').panel.state     # 1 while a button is on
op('/project1/ui/level1').panel.u        # 0..1 along the slider
op('/project1/ui/level1').par.value0     # the slider's value in its range
```

Or run code when they change, with a Panel Execute DAT:

```python
pe = base.create(panelexecuteDAT, 'ui_exec')
pe.par.panels = 'ui/play1'        # default '..', the COMP the DAT is in
pe.par.panelvalue = 'state'       # default 'select'
pe.par.offtoon = True
```

Its callbacks (`onOffToOn`, `whileOn`, `onOnToOff`, `whileOff`, `onValueChange`) each run only when their toggle is
on, and get a `panelValue` with `.name` and `.val`. A Parameter Execute DAT on `value0` works too, as does a Panel
CHOP.

---

## Checking a UI

- **`td_view` on the container** renders the panel through its viewer, and says when the image is blank.
- **`td_panel_click(path, u, v)`** clicks at u,v (0 to 1 from the panel's bottom-left). Then check the result:
  `td_op` for `value0`, `td_values` on a Panel CHOP, or `td_view` again.
- A panel that should be visible but views as black is often just transparent: `bgalpha` defaults to 0.

## Windows

```python
w = base.create(windowCOMP, 'window1')
w.par.winop = ui                  # the panel to show
w.par.winw = 1280
w.par.winh = 720
w.par.borders = True
w.par.winopen.pulse()             # open as its own window
```

`winclose` closes it. For a show, use the Perform Window rather than separate windows.
