# CHOPs Reference

CHOPs carry **channels**: named arrays of samples at a sample rate. A control value is a channel with one sample; a
CHOP that runs in time (audio, a time-sliced Noise CHOP) makes new samples every frame.

Snippets assume `base` is the COMP you're building in, e.g. `base = op('/project1')`.

---

## Reading Values

```python
c = op('/project1/lfo1')
c['chan1'].eval()        # a channel's current value (its last sample)
c[0][0]                  # first channel, first sample
c['chan1'].vals          # every sample, as a list
c.numChans, c.numSamples
c.chans('t?')            # channels matching a pattern
```

- In a parameter expression, `op('lfo1')['chan1']` is cheap: TD evaluates simple expressions like it in its own
  optimized engine.
- `td_values` gives each channel's minimum, maximum, mean and last value, and makes the CHOP cook first.

---

## Sources

| Operator | Makes | Key parameters |
|----------|-------|----------------|
| `constantCHOP` | Named constant channels | a `const` sequence: `const0name`, `const0value` |
| `lfoCHOP` | An oscillator over time | `wavetype` (`sin`, `tri`, `ramp`, `square`, `pulse`, `normal`), `frequency`, `amp`, `offset` |
| `noiseCHOP` | Noise | `type`, `period`, `amp`, `seed`, `channelname`, `timeslice` |
| `patternCHOP` | A fixed array of samples | `wavetype`, `length`, `channelname`, `amp` |
| `timerCHOP` | Timers, cycles and segments | see below |
| `countCHOP` | A counter driven by its input | `output`, `limitmin`, `limitmax`, `offtoon` |
| `beatCHOP` | Ramps and pulses at the project tempo | |
| `mouseinCHOP`, `keyboardinCHOP` | User input | |
| `oscinCHOP`, `midiinCHOP`, `dmxinCHOP` | Network and devices (`td_guide` topic `networking`) | |
| `audiodeviceinCHOP`, `audiofileinCHOP` | Audio (`td_guide` topic `audio`) | |
| `infoCHOP`, `performCHOP` | An operator's or TD's own state | |
| `parameterCHOP` | Parameters as channels | `ops`, `parameters`, `builtin` |

```python
k = base.create(constantCHOP, 'ctrl')
k.par.const0name = 'speed'
k.par.const0value = 0.5

lfo = base.create(lfoCHOP, 'lfo1')
lfo.par.wavetype = 'sin'
lfo.par.frequency = 0.25        # cycles per second
```

With `td_set_par`, a Constant CHOP's channels are a sequence: `const: [{name: "speed", value: 0.5}, {name: "size",
value: 2}]`.

---

## Processing

| Operator | Does |
|----------|------|
| `mathCHOP` | Gain and offset (`gain`, `preoff`, `postoff`), remap (`fromrange1/2` to `torange1/2`), combine channels (`chanop`) or inputs (`chopop`) |
| `filterCHOP` | Smooths: `type` (`gauss`, `box`, `oneeuro`, ...) and `width` |
| `lagCHOP` | Eases toward the input: `lag1` going up, `lag2` going down |
| `logicCHOP` | Values to 0 or 1 (`convert`), then combines (`chanop`, `chopop`) |
| `triggerCHOP` | An attack-decay-sustain-release envelope from a trigger |
| `speedCHOP` | Integrates: adds its input each second |
| `slopeCHOP` | Differentiates: rate of change |
| `countCHOP` | Counts on and off events |
| `limitCHOP` | Clamps, loops or zigzags into a range |
| `selectCHOP` | Picks channels (`chops`, `channames` patterns), from anywhere |
| `renameCHOP`, `mergeCHOP`, `shuffleCHOP`, `reorderCHOP` | Rename, combine, reshape channels |
| `trailCHOP` | Keeps a history of its input (`wlength` seconds) |
| `holdCHOP` | Samples and holds on a trigger |
| `nullCHOP` | End of a chain; `cooktype` `selective` stops needless downstream cooks |

```python
m = base.create(mathCHOP, 'remap')
m.par.fromrange1 = 0
m.par.fromrange2 = 1
m.par.torange1 = -10
m.par.torange2 = 10
```

---

## Timer CHOP

```python
t = base.create(timerCHOP, 'timer1')
t.par.length = 5                # lengthunits 'seconds' by default
t.par.cycle = True              # loop
t.par.cyclelimit = False        # forever: with it on, it stops after maxcycles (4)
t.par.start.pulse()             # nothing happens until Start
```

- **It waits for a Start pulse** (`start`; `initialize` resets it to the beginning). With `td_set_par`:
  `{"start": {"pulse": true}}`.
- **It runs once by default** (`cycle` off). With `cycle` on, `cyclelimit` is on and `maxcycles` is 4.
- Channels: `timer_fraction` (0 to 1), `ready`, `running`, `done`. More come from the Outputs page.
- `ondone` (default `donothing`) can re-initialize or restart it when done.
- Callbacks (`onStart`, `onCycle`, `onDone`, ...) go in the DAT named by `callbacks`.

---

## Time Slicing

- A **time-sliced** CHOP outputs only the samples since the last frame; its last sample is "now". Audio CHOPs and the
  Timer CHOP work this way.
- **A Noise CHOP is not time-sliced by default:** it's a fixed curve (600 samples, 0 to 10 seconds at 60 fps) that
  doesn't change over time. Turn on `timeslice` for a value that moves.
- `patternCHOP` makes a fixed array (`length`, default 1000): good for instancing, one sample per instance.

---

## Traps

- **A CHOP nobody reads doesn't cook.** With no output wire, parameter reference or export, its values go stale.
  `td_values` cooks it before reading.
- **Logic CHOP:** `convert` `gt`, `ge`, `lt` and `le` ignore `boundmin`/`boundmax`; only `bound` (0 outside the
  bounds) uses them. To threshold at a value, use `bound`, or a Math CHOP offset before `pos`.
- **Parameter CHOP reads custom parameters only** until you turn on `builtin` (for `tx` and the like).
- **Lag CHOP has two lags:** `lag1` for rising values, `lag2` for falling. Set both.
- **Null CHOP's `cooktype`** is `auto`, `always` or `selective`; there's no manual setting.
- **CHOP Execute DAT** fires nothing until its `chop` parameter is set and a callback toggle is on (`offtoon`,
  `whileon`, `ontooff`, `whileoff`, `valuechange`). See `td_guide` topic `patterns`.
- **Merging CHOPs of different lengths or rates:** the Merge CHOP stretches or trims them (`align`); check
  `numSamples` with `td_values` if values look wrong.
- **Channel names are patterns** in Select, Rename and Math CHOPs: `t[xyz]` matches `tx ty tz`, `*` matches all.
