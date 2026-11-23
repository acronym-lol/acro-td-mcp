# TouchDesigner Operator Reference

A practical reference for working with TouchDesigner operators programmatically: the families, the defaults that
catch people out, converting between families, and every operator type available to `create()`.

---

## Operator Family Overview

TouchDesigner organizes all operators into seven families. Each family processes a different data type, and every
type name ends with its family.

| Family | Suffix | Data Type | Common Uses |
|--------|--------|-----------|-------------|
| **TOP** | `TOP` | Textures, images, video | Compositing, image processing, video playback, render output, GPU compute |
| **CHOP** | `CHOP` | Channels (arrays of samples) | Motion data, audio, animation curves, sensor input, control signals |
| **SOP** | `SOP` | 3D surface geometry | Modeling, procedural geometry, point clouds, mesh manipulation |
| **POP** | `POP` | GPU 3D point data | GPU particles, point clouds, real-time geometry (new in 2025) |
| **DAT** | `DAT` | Text, tables, scripts | Data storage, scripting, network I/O, serial communication |
| **COMP** | `COMP` | Components (containers) | UI panels, 3D objects, replicators, custom components |
| **MAT** | `MAT` | Materials and shaders | Surface appearance, GLSL shaders, PBR rendering |

**Type names are lower case before the family:** `choptoDAT`, `dattoCHOP`, `toptoCHOP`, `moviefileinTOP`,
`audiospectrumCHOP`. `td_op` with `type` says whether a name exists and suggests the closest ones.

### Signal Flow

Operators wire left to right within one family. Data crosses families through conversion operators, which take the
source in a parameter rather than a wire (see [Data Conversion](#data-conversion-between-families)).

---

## Defaults That Bite

Defaults that make a fresh operator do something other than what you'd guess. All checked on TouchDesigner
2025.32820.

| Operator | Default | What it means |
|----------|---------|---------------|
| Composite TOP | `operand` is `multiply` | Set it; with `over`, input 0 goes on top |
| Constant TOP | opaque white (`colorr/g/b` and `alpha` 1) | Set the colour you want |
| Any TOP | 8-bit formats such as `rgba8fixed` | Values clamp to 0..1; use `rgba16float` or `rgba32float` for data |
| GLSL TOP | `premultrgbbyalpha` on | Colors page uniforms are multiplied by their alpha; send data on the Vectors page |
| GLSL TOP | uniforms come only from the Vectors/Colors pages | An unassigned uniform reads 0 (see `td_guide` topic `glsl`) |
| Geometry COMP | contains `torus1`, a Torus POP with render and display on | It renders with your geometry until you turn its flags off |
| Camera COMP | at 0,0,0 | Move it back (`tz` 5) to see what's at the origin |
| PBR MAT | `metallic` 1 | Looks dark without an Environment Light COMP; set 0 for non-metals |
| Timer CHOP | waits for a `start` pulse; `cycle` off | Runs once. With `cycle` on, `cyclelimit` is on and `maxcycles` 4, so it stops after 4 |
| Logic CHOP | `convert` `gt`, `ge`, `lt`, `le` | These ignore `boundmin`/`boundmax`; only `bound` uses them |
| Parameter CHOP | `builtin` off | Reads custom parameters only; turn `builtin` on for `tx` and the like |
| Lag CHOP | `lag1`, `lag2` | Two values: lagging up and lagging down |
| Null CHOP | `cooktype` `auto` | Options are `auto`, `always`, `selective`; there's no manual, and the Null TOP has none |
| Particle POP | `maxparticles` 1000 | Births stop at the cap: keep it at least birth rate x life |
| Force Radial POP | `globforcemult` 0 | Its Global Force (gravity) does nothing until this is above 0 |
| Math Mix POP | Combine block `comb0oper` `none` | Does nothing until you choose an operation |
| Text COMP | `type` `string` | `wordwrap` only wraps with `type` set to `multiline` |
| Button and Slider COMPs | a name not ending in a digit gets a `1` | `create(buttonCOMP, 'play')` makes `play1` |
| CHOP, DAT, OP and Parameter Execute DATs | nothing to watch | Set `chop`, `dat` or `op` (plus `pars`) or they never fire |
| Execute DAT | every callback toggle off | Turn on `framestart`, `start` and so on |

---

## SOPs vs POPs (GPU 3D)

**POPs (Point Operators)** are the newest family, added in TouchDesigner 2025: GPU-accelerated points, particles,
point clouds and geometry. SOPs run on the CPU.

| Aspect | SOPs | POPs |
|--------|------|------|
| Processing | CPU | GPU |
| Point count | Thousands | Millions+ |
| Data storage | Point arrays | GPU buffers |
| Real-time animation | Limited | Excellent |

**When to use POPs:** real-time particles, point clouds (Kinect, ZED, LiDAR), most new 3D work.

**When to use SOPs:** modeling operations POPs don't have yet (Boolean, Bridge), older projects.

For POPs in depth, `td_guide(topic="pops")`.

---

## Universal Operators

### null: Passthrough and Breakpoint

Every family has one.

```python
n = base.create(nullSOP, 'null_geo')
n = base.create(nullTOP, 'null_img')
n = base.create(nullCHOP, 'null_chan')
n = base.create(nullDAT, 'null_data')
```

Use nulls as output endpoints and stable reference targets: change everything upstream without breaking whatever
references the null.

### select: Reference from Elsewhere

Every family has one. It brings in an operator from anywhere without a wire.

```python
s = base.create(selectSOP, 'select_geo')
s.par.sops = op('/project/geometry/null_output')
```

### switch: Choose an Input

TOP, CHOP, SOP, POP, DAT and MAT have one.

```python
sw = base.create(switchTOP, 'switch_source')
sw.par.index = 0  # selects first input
```

### merge: Combine Inputs

CHOP, SOP, POP and DAT have one: CHOPs combine channels, SOPs and POPs concatenate geometry, DATs join tables. There
is no Merge TOP: layer images with a Composite TOP (`compositeTOP`) and choose its `operand`.

```python
m = base.create(mergeSOP, 'merge_all')
```

---

## Data Conversion Between Families

Conversion operators name their source in a parameter: you can't wire across families.

```python
c2d = base.create(choptoDAT, 'chop_to_dat')     # one row per channel
c2d.par.chop = chop_source

d2c = base.create(dattoCHOP, 'dat_to_chop')     # a table becomes channels
d2c.par.dat = dat_source

t2c = base.create(toptoCHOP, 'top_to_chop')     # pixels become channels
t2c.par.top = top_source

c2t = base.create(choptoTOP, 'chop_to_top')     # one pixel per sample
c2t.par.chop = chop_source

s2d = base.create(soptoDAT, 'sop_to_dat')       # points or primitives as rows
s2d.par.sop = sop_source

s2c = base.create(soptoCHOP, 'sop_to_chop')     # point attributes as channels
s2c.par.sop = sop_source

ce = base.create(chopexecuteDAT, 'chop_exec')   # Python when CHOP values change
ce.par.chop = chop_source                       # nothing fires until this is set
```

### Conversion Quick Reference

| From | To | Operator |
|------|----|----------|
| CHOP | DAT | `choptoDAT` |
| DAT | CHOP | `dattoCHOP` |
| TOP | CHOP | `toptoCHOP` |
| CHOP | TOP | `choptoTOP` |
| SOP | DAT | `soptoDAT` |
| SOP | CHOP | `soptoCHOP` |
| DAT | SOP | `dattoSOP` |
| CHOP | SOP | `choptoSOP` |
| SOP, TOP, CHOP, DAT | POP | `soptoPOP`, `toptoPOP`, `choptoPOP`, `dattoPOP` |
| POP | SOP, TOP, CHOP, DAT | `poptoSOP`, `poptoTOP`, `poptoCHOP`, `poptoDAT` |
| TOP | Python | `top.numpyArray()` |

---

## Complete Operator Type Lists

Every operator type in TouchDesigner 2025.32820, by the Python name `create()` takes. POPs are listed in
`td_guide(topic="pops")`. A newer build may have more: `td_op` with `type` tells you whether a name exists.

### SOPs (Geometry): 115

**Primitives:** boxSOP, circleSOP, fontSOP, gridSOP, lineSOP, rectangleSOP, sphereSOP, superquadSOP, textSOP, torusSOP, tubeSOP

**Procedural:** fractalSOP, isosurfaceSOP, lsystemSOP, metaballSOP, noiseSOP, sprinkleSOP

**Modeling:** addSOP, alignSOP, attributeSOP, attributecreateSOP, basisSOP, blendSOP, booleanSOP, bridgeSOP, capSOP, carveSOP, clipSOP, convertSOP, copySOP, creepSOP, curveclaySOP, curvesectSOP, deleteSOP, divideSOP, extrudeSOP, facetSOP, filletSOP, fitSOP, groupSOP, holeSOP, joinSOP, latticeSOP, limitSOP, linethickSOP, lodSOP, magnetSOP, materialSOP, modelSOP, pointSOP, polyloftSOP, polypatchSOP, polyreduceSOP, polysplineSOP, polystitchSOP, primitiveSOP, profileSOP, projectSOP, railsSOP, raySOP, refineSOP, resampleSOP, revolveSOP, skinSOP, sortSOP, stitchSOP, subdivideSOP, surfsectSOP, sweepSOP, textureSOP, transformSOP, trimSOP, tristripSOP, twistSOP, vertexSOP, wireframeSOP

**Deformation and skinning:** armSOP, bonegroupSOP, captureSOP, captureregionSOP, claySOP, deformSOP, inversecurveSOP, jointSOP, xdeformSOP

**Simulation:** forceSOP, particleSOP, springSOP

**Data and conversion:** cacheSOP, choptoSOP, dattoSOP, poptoSOP, rasterSOP, sequenceblendSOP, shaderSOP, spriteSOP, traceSOP, trailSOP

**Files and devices:** alembicSOP, facetrackSOP, fileinSOP, kinectSOP, objectmergeSOP, oculusriftSOP, openvrSOP, zedSOP

**Routing:** importselectSOP, inSOP, mergeSOP, nullSOP, outSOP, selectSOP, switchSOP

**Scripting:** cplusplusSOP, scriptSOP


### TOPs (Textures and Images): 148

**Generate:** circleTOP, constantTOP, noiseTOP, rampTOP, rectangleTOP, svgTOP, textTOP, webrenderTOP

**Composite:** addTOP, compositeTOP, crossTOP, differenceTOP, insideTOP, layermixTOP, matteTOP, multiplyTOP, outsideTOP, overTOP, screenTOP, subtractTOP, underTOP

**Colour:** channelmixTOP, chromakeyTOP, functionTOP, hsvadjustTOP, hsvtorgbTOP, levelTOP, limitTOP, lookupTOP, lumalevelTOP, mathTOP, monochromeTOP, opencolorioTOP, reorderTOP, rgbkeyTOP, rgbtohsvTOP, thresholdTOP, tonemapTOP

**Filter and transform:** antialiasTOP, bloomTOP, blurTOP, convolveTOP, cornerpinTOP, cropTOP, displaceTOP, edgeTOP, embossTOP, fitTOP, flipTOP, layoutTOP, lensdistortTOP, lumablurTOP, mirrorTOP, normalmapTOP, opticalflowTOP, packTOP, projectionTOP, remapTOP, resolutionTOP, slopeTOP, spectrumTOP, tileTOP, transformTOP

**3D and rendering:** cubemapTOP, depthTOP, pointtransformTOP, prefiltermapTOP, renderTOP, renderpassTOP, renderselectTOP, rendersimpleTOP, ssaoTOP, texture3dTOP

**GPU code:** cplusplusTOP, glslTOP, glslmultiTOP, scriptTOP

**Feedback and caching:** cacheTOP, cacheselectTOP, feedbackTOP, timemachineTOP

**Analysis:** analyzeTOP, blobtrackTOP

**Conversion:** choptoTOP, pointfileinTOP, pointfileselectTOP, poptoTOP

**Files and media:** moviefileinTOP, moviefileoutTOP, photoshopinTOP, substanceTOP, substanceselectTOP

**Video in and out:** directdisplayoutTOP, directxinTOP, directxoutTOP, engineoutTOP, ndiinTOP, ndioutTOP, notchTOP, renderstreaminTOP, renderstreamoutTOP, screengrabTOP, sharedmeminTOP, sharedmemoutTOP, st2110inTOP, st2110outTOP, syphonspoutinTOP, syphonspoutoutTOP, touchinTOP, touchoutTOP, videodeviceinTOP, videodeviceoutTOP, videostreaminTOP, videostreamoutTOP

**Cameras, sensors and VR:** kinectTOP, kinectazureTOP, kinectazureselectTOP, leapmotionTOP, mosysTOP, ncamTOP, oakselectTOP, oculusriftTOP, openvrTOP, orbbecTOP, orbbecselectTOP, ousterTOP, ousterselectTOP, realsenseTOP, sickTOP, stypeTOP, zedTOP, zedselectTOP

**Projection mapping:** mpcdiTOP, scalabledisplayTOP, viosoTOP

**NVIDIA:** nvidiabackgroundTOP, nvidiadenoiseTOP, nvidiaflexTOP, nvidiaflowTOP, nvidiartxvideoTOP, nvidiaupscalerTOP

**Routing:** importselectTOP, inTOP, nullTOP, opviewerTOP, outTOP, selectTOP, switchTOP


### CHOPs (Channels): 184

**Generate:** constantCHOP, legacyoscillatorCHOP, lfoCHOP, noiseCHOP, patternCHOP, pulseCHOP, scurveCHOP, waveCHOP

**Time:** abletonlinkCHOP, beatCHOP, clockCHOP, countCHOP, keyframeCHOP, sequencerCHOP, speedCHOP, timecodeCHOP, timelineCHOP, timerCHOP

**Math and logic:** angleCHOP, expressionCHOP, functionCHOP, inversecurveCHOP, inversekinCHOP, limitCHOP, logicCHOP, mathCHOP, transformCHOP, transformxyzCHOP

**Filter and smooth:** bandeqCHOP, envelopeCHOP, filterCHOP, lagCHOP, parametriceqCHOP, passfilterCHOP, slopeCHOP, springCHOP, triggerCHOP

**Channel editing:** analyzeCHOP, attributeCHOP, blendCHOP, clipCHOP, clipblender67CHOP, clipblenderCHOP, clipblenderosCHOP, compositeCHOP, copyCHOP, crossCHOP, cycleCHOP, delayCHOP, deleteCHOP, eventCHOP, extendCHOP, fanCHOP, feedbackCHOP, holdCHOP, interpolateCHOP, joinCHOP, lookupCHOP, mergeCHOP, overrideCHOP, recordCHOP, renameCHOP, reorderCHOP, replaceCHOP, resampleCHOP, shiftCHOP, shuffleCHOP, sortCHOP, spliceCHOP, stretchCHOP, timesliceCHOP, trailCHOP, trimCHOP, warpCHOP, xblendCHOP, xclipblenderCHOP

**Audio:** audiobandeqCHOP, audiobinauralCHOP, audiodeviceinCHOP, audiodeviceoutCHOP, audiodynamicsCHOP, audioenvelopeCHOP, audiofileinCHOP, audiofileoutCHOP, audiofilterCHOP, audiomixCHOP, audiomovieCHOP, audiondiCHOP, audiooscillatorCHOP, audioparaeqCHOP, audiopitchshiftCHOP, audioplayCHOP, audiorenderCHOP, audiospectrumCHOP, audiostreaminCHOP, audiostreamoutCHOP, audiovstCHOP, audiowebrenderCHOP, oculusaudioCHOP, phonemeCHOP, pitchCHOP, spectrumCHOP

**User input:** gestureCHOP, handleCHOP, joystickCHOP, keyboardinCHOP, mouseinCHOP, mouseoutCHOP, panelCHOP, renderpickCHOP, tabletCHOP

**Tracking and sensors:** blacktraxCHOP, blobtrackCHOP, bodytrackCHOP, facetrackCHOP, freedinCHOP, freedoutCHOP, hokuyoCHOP, kinectCHOP, kinectazureCHOP, leapmotionCHOP, leuzerod4CHOP, mosysCHOP, ncamCHOP, oakdeviceCHOP, oakselectCHOP, oculusriftCHOP, openvrCHOP, optitrackinCHOP, pantiltCHOP, posistagenetCHOP, realsenseCHOP, stypeinCHOP, stypeoutCHOP, zedCHOP

**Protocols and devices:** dmxinCHOP, dmxoutCHOP, engineoutCHOP, ltcinCHOP, ltcoutCHOP, midiinCHOP, midiinmapCHOP, midioutCHOP, oscinCHOP, oscoutCHOP, pipeinCHOP, pipeoutCHOP, renderstreaminCHOP, serialCHOP, sharedmeminCHOP, sharedmemoutCHOP, st2110deviceCHOP, syncinCHOP, syncoutCHOP, touchinCHOP, touchoutCHOP

**Lasers:** etherdreamCHOP, heliosdacCHOP, laserCHOP, laserdeviceCHOP, pangolinCHOP

**Scene and info:** bulletsolverCHOP, hogCHOP, infoCHOP, objectCHOP, parameterCHOP, performCHOP, phaserCHOP

**Conversion:** dattoCHOP, fileinCHOP, fileoutCHOP, poptoCHOP, scanCHOP, soptoCHOP, toptoCHOP

**Routing:** bindCHOP, importselectCHOP, inCHOP, nullCHOP, outCHOP, selectCHOP, switchCHOP

**Scripting:** cplusplusCHOP, scriptCHOP


### DATs (Data and Text): 76

**Text and tables:** jsonDAT, tableDAT, textDAT, xmlDAT

**Callbacks:** chopexecuteDAT, datexecuteDAT, executeDAT, opexecuteDAT, panelexecuteDAT, parameterexecuteDAT, pargroupexecuteDAT

**Table editing:** convertDAT, evaluateDAT, insertDAT, lookupDAT, mergeDAT, reorderDAT, selectDAT, sortDAT, substituteDAT, transposeDAT

**Conversion:** choptoDAT, poptoDAT, soptoDAT

**Files:** fileinDAT, fileoutDAT, folderDAT, mediafileinfoDAT

**Network and protocols:** artnetDAT, dmxmapDAT, mqttclientDAT, ndiDAT, oscinDAT, oscoutDAT, serialDAT, socketioDAT, tcpipDAT, tuioinDAT, udpinDAT, udpoutDAT, udtinDAT, udtoutDAT, webDAT, webclientDAT, webrtcDAT, webserverDAT, websocketDAT

**MIDI and devices:** etherdreamDAT, keyboardinDAT, midieventDAT, midiinDAT, mpcdiDAT, multitouchinDAT

**Lists of devices:** audiodevicesDAT, monitorsDAT, serialdevicesDAT, videodevicesDAT

**Scene inspection:** clipDAT, engineoutDAT, errorDAT, examineDAT, indicesDAT, infoDAT, opfindDAT, parameterDAT, performDAT, renderpickDAT

**Logging:** fifoDAT

**Routing:** inDAT, nullDAT, outDAT, switchDAT, touchinDAT, touchoutDAT

**Scripting:** cplusplusDAT, scriptDAT


### COMPs (Components): 42

**Containers:** baseCOMP, containerCOMP

**Panels (UI):** buttonCOMP, fieldCOMP, graphCOMP, listCOMP, opviewerCOMP, parameterCOMP, sliderCOMP, tableCOMP, textCOMP, widgetCOMP

**3D objects:** ambientlightCOMP, blendCOMP, boneCOMP, cameraCOMP, camerablendCOMP, constraintCOMP, environmentlightCOMP, geometryCOMP, geotextCOMP, glslCOMP, handleCOMP, lightCOMP, nullCOMP

**Simulation:** actorCOMP, bulletsolverCOMP, forceCOMP, nvidiaflexsolverCOMP, nvidiaflowemitterCOMP

**Files and scenes:** fbxCOMP, usdCOMP

**Animation and time:** animationCOMP, timeCOMP

**Other:** annotateCOMP, engineCOMP, networkCOMP, replicatorCOMP, selectCOMP, sharedmeminCOMP, sharedmemoutCOMP, windowCOMP


### MATs (Materials): 18

**Lit:** pbrMAT, phongMAT

**Unlit and styles:** constantMAT, depthMAT, lineMAT, pointMAT, pointspriteMAT, wireframeMAT

**Custom shaders:** glslMAT

**Routing:** inMAT, nullMAT, outMAT, selectMAT, sharedmeminMAT, sharedmemoutMAT, switchMAT, touchinMAT, touchoutMAT


---

## Parameter Discovery

Never guess a parameter name: they're short internal names (`resolutionw`, not "Resolution").

```
td_op(type="noiseTOP")                          -> every parameter of a type, by page, with defaults
td_op(type="noiseTOP", pars="resolution* type") -> details: label, default, menu items, limits
td_op(path="/project1/noise1")                  -> what's changed from default, wires, flags, problems
td_op(path="/project1/noise1", pars="period")   -> one parameter in full, with its expression or bind
td_set_par(path="/project1/noise1", pars={"period": 2, "amp": {"expr": "absTime.seconds % 1"}})
td_children(path="/", depth=2, type="TOP")      -> what's there
```

A wrong name in `td_set_par` or `td_build` fails and lists the closest real names; a bad menu item lists the
closest items.

### Operator members, not parameters

`name`, `nodeX`, `nodeY`, `nodeWidth`, `nodeHeight`, `comment`, `tags`, `docked`, `inputs`, `outputs`, `render` and
`display` are attributes of the operator itself: `n.nodeX = 200`, not `n.par.nodeX`. Most COMPs also have the
parameters `externaltox`, `enableexternaltox` and `clone`.

### Parameter Modes

| Mode | Description | `td_set_par` |
|------|-------------|--------------|
| `ParMode.CONSTANT` | A fixed value | a plain value |
| `ParMode.EXPRESSION` | Python expression, evaluated when needed | `{"expr": "..."}` |
| `ParMode.EXPORT` | Driven by a CHOP channel | |
| `ParMode.BIND` | Two-way link to another parameter | `{"bind": "..."}` |

### Example: Create and Configure an Operator

```python
n = base.create(noiseTOP, 'noise1')

n.par.resolutionw = 1920
n.par.resolutionh = 1080
n.par.mono = True
n.par.period = 2.0

# Position in the network editor: members, not parameters
n.nodeX = 200
n.nodeY = -100
```
