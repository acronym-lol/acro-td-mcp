# TouchDesigner POPs Reference

POPs (Point Operators) are TouchDesigner's GPU-accelerated operator family for 3D data manipulation. Introduced in TouchDesigner 2025, POPs enable working with millions of points in real-time—a significant performance improvement over CPU-based SOPs.

---

## Critical: POPs vs SOPs

POPs are designed as a modern replacement for SOPs in performance-critical scenarios. The key difference is **GPU vs CPU processing**.

| Aspect | SOPs (Legacy) | POPs (Modern) |
|--------|---------------|---------------|
| Processing | CPU | GPU |
| Point Count | Thousands | Millions+ |
| Performance | Limited by CPU cores | Massively parallel |
| Shader Required | No | No (built-in compute) |
| Data Storage | Point arrays | Texture buffers |
| Real-time Animation | Limited | Excellent |

### When to Use POPs

- Large point counts (10K+ points)
- Real-time particle simulation
- Point cloud manipulation from sensors (Kinect, ZED, LiDAR)
- GPU-accelerated geometry animation
- Performance-critical applications

### When to Use SOPs

- Modeling operations not yet in POPs (Boolean, Bridge, etc.)
- Legacy project compatibility
- Operations requiring CPU-side manipulation
- Specific SOP-only features you need

---

## Traps

- **Points render only as point primitives.** A POP of bare points (no primitives) draws nothing, with no warning,
  even with a Point Sprite MAT. The Point Generator POP makes point primitives by default (`createpointprim`); the
  Point Sprite MAT only sets their size and colour.
- **Attribute names differ from SOPs:** colour is `Color` (not `Cd`), texture coordinates `Tex` (not `uv`), point
  size `PointScale` (not `pscale`).
- **A GLSL MAT that reads `Cd` or `N` makes POP geometry vanish,** silently: no compile error, only a Render TOP
  warning about texture coordinates. Use `TDPointColor()` and `TDNormal()` (see `td_guide` topic `glsl`).
- **A new Geometry COMP already holds `torus1`, a Torus POP with its render and display flags on.** Turn its flags off
  or destroy it (on a later frame than the COMP was made), or it renders along with your geometry.
- **Particle POP:** births stop at `maxparticles` (default 1000), so keep it at least birth rate x life. It needs an
  input POP to emit from and `targetpop` set to the Null POP at the end of its loop.
- **Force Radial POP:** its Global Force (`globforcex/y/z`) does nothing until `globforcemult` is above 0 (default 0);
  the same goes for wind and `windspeedmult`.
- **Math Mix POP:** its Combine block starts with Operation `none` (`comb0oper`), so it changes nothing until you
  pick one and set its scopes.
- **`TDPerlinNoise()` and `TDSimplexNoise()` work in GLSL POPs,** as in GLSL TOPs.

---

## What Are POPs?

POPs (Point Operators) are the seventh operator family in TouchDesigner, added in 2025. They run entirely on the GPU and manipulate 3D data: points, polygons, point clouds, particles, and line strips.

**Key characteristics:**
- **GPU-native**: All computation runs on the graphics card
- **Attribute-based**: Points carry named data (position, color, velocity, custom)
- **About 100 operators**: generation, simulation and analysis
- **No shaders required**: Complex operations without writing GLSL
- **System requirements**: Minimum 4GB VRAM, 8GB recommended

---

## Core Concepts

### Attributes

Every point in POPs carries named attributes. The Attribute POP creates, modifies, renames, or deletes attributes.

| Attribute | Type | Description |
|-----------|------|-------------|
| `P` | vec3 | Position (X, Y, Z) |
| `N` | vec3 | Normal vector |
| `Color` | vec4 | RGBA color (Cd in SOPs) |
| `Tex` | vec2/3 | Texture coordinates |
| `PointScale` | float | Per-point scale factor |
| `LineWidth` | float | Line rendering width |
| Custom | any | User-defined attributes |

**Particle-specific attributes:**

| Attribute | Type | Description |
|-----------|------|-------------|
| `PartId` | int | Unique particle identifier |
| `PartVel` | vec3 | Velocity (units/second) |
| `PartAge` | float | Time since birth (seconds) |
| `PartLifeSpan` | float | Total lifespan (seconds) |
| `PartForce` | vec3 | Accumulated forces |
| `PartMass` | float | Particle mass |
| `PartDrag` | float | Drag coefficient |
| `PartDeath` | bool | Flag for removal |

### Feedback Loops

Particle systems keep their state between frames through a loop. The Particle POP closes it itself:

```
Particle POP → [Force POPs] → [Noise/Transform] → Null POP
     ↑                                                |
     └─────────── Target Feedback Loop ───────────────┘
```

**Setup:**
1. Create a Particle POP as the source
2. Chain force and transform operations
3. End with a Null POP
4. Set the Particle POP's Target Feedback Loop POP (`targetpop`) to the Null POP

The Particle POP reads the Null POP's previous frame to continue the simulation. A Feedback POP does the same for
any POP chain: it feeds a target POP's previous frame back in, so data can change a little each frame.

### GPU Processing

POPs leverage GPU parallelism through compute shaders. Each point is processed independently, enabling:
- Millions of simultaneous operations
- Real-time physics simulation
- Complex noise and procedural generation
- Interactive frame rates for massive point clouds

---

## Particle Simulation

### Particle POP Setup

The Particle POP creates and simulates GPU-accelerated particles.

```python
# base is the COMP you're building in, e.g. base = op('/project1')
emitter = base.create(spherePOP, 'emitter')       # particles are born at its points
particle = base.create(particlePOP, 'particle1')
particle.inputConnectors[0].connect(emitter)
particle.par.birthrate = 1000          # particles per second
particle.par.life = 3.0                # seconds
particle.par.lifevariance = 0.5        # fraction of life
particle.par.maxparticles = 5000       # at least birth rate x life, or births stop at the cap
out = base.create(nullPOP, 'particles_out')
out.inputConnectors[0].connect(particle)  # force POPs go in between
particle.par.targetpop = out           # Target Feedback Loop POP: the end of the loop
```

Like a Timer CHOP, the simulation runs from Initialize and Start (`initialize` and `start` pulses).

### Physics Integration

When time integration is enabled, the Particle POP updates particles using:

**Velocity update:** `V(t+1) = V(t) + (F/m) * dt`
**Position update:** `P(t+1) = P(t) + V(t+1) * dt`
**Drag force:** `F_drag = Drag * V^2`
**Velocity damping:** `V(t+1) = V(t+1) * (1 - VelocityDamping)`

### Birth/Death Lifecycle

**Birth:**
- Constant rate (particles per second) or attribute-driven
- Initial position from source geometry
- Initial velocity from parameters or attributes

**Death:**
- Automatic when `PartAge >= PartLifeSpan`
- Manual via `PartDeath` attribute (when enabled)
- Limit constraints (boundary collision)

### Forces

Apply forces using dedicated POPs or the `PartForce` attribute:

**Force Radial POP:** Radial attraction/repulsion from a point
```python
force = base.create(forceradialPOP, 'force1')
force.par.posx = 0                 # centre of the force
force.par.posy = 0
force.par.posz = 0
force.par.radialstrength = -1      # negative pulls in
force.par.falloffradius = 2
force.par.globforcemult = 1        # Global Force (gravity) is off until this is above 0
```

**Field POP:** Adds a `Weight` attribute, 0 to 1 by whether each point is inside a 3D shape (sphere, box, plane...).
Multiply a force by it to confine the force to a region.

**Noise POP:** Apply noise to any attribute including PartForce

---

## Common POP Operators

### Geometry Sources

| Operator | Description |
|----------|-------------|
| `Point Generator POP` | Randomly distribute points in a volume |
| `Grid POP` | Create a regular grid of points |
| `Sphere POP` | Generate sphere geometry |
| `Box POP` | Generate box geometry |
| `Circle POP` | Generate circle/disc geometry |
| `Torus POP` | Generate torus geometry |
| `Line POP` | Create line primitives |
| `Curve POP` | Create curve primitives |
| `SOP to POP` | Convert SOP geometry to POPs |
| `Point File In POP` | Load point data from files (.ply, .exr, .obj) |

### Data Flow

| Operator | Description |
|----------|-------------|
| `Null POP` | Passthrough/endpoint (feedback target) |
| `Select POP` | Reference a POP from elsewhere |
| `Switch POP` | Choose between inputs |
| `Merge POP` | Combine multiple inputs |
| `Copy POP` | Duplicate points/primitives |
| `Delete POP` | Remove points by group/attribute |
| `In POP` / `Out POP` | Component I/O |

### Transform & Modify

| Operator | Description |
|----------|-------------|
| `Transform POP` | Translate, rotate, scale |
| `Noise POP` | Apply noise to any attribute |
| `Math POP` | Mathematical operations on attributes |
| `Math Mix POP` | Blend attributes between inputs |
| `Math Combine POP` | Combine attributes with operators |
| `Normalize POP` | Normalize vector attributes |
| `Limit POP` | Constrain to bounding box |

### Forces & Simulation

| Operator | Description |
|----------|-------------|
| `Particle POP` | Main particle emitter/simulator |
| `Feedback POP` | Enable feedback loops |
| `Force Radial POP` | Point-based attraction/repulsion |
| `Field POP` | 0 to 1 `Weight` by distance to a shape |

### Analysis

| Operator | Description |
|----------|-------------|
| `Analyze POP` | Compute statistics (min/max/avg) |
| `Proximity POP` | Find nearest neighbors |
| `Connectivity POP` | Identify connected components |
| `Neighbor POP` | Access neighboring point data |
| `Normal POP` | Calculate surface normals |

### Lookup & Control

| Operator | Description |
|----------|-------------|
| `Lookup Channel POP` | Drive attributes from CHOPs |
| `Lookup Texture POP` | Sample TOPs for attribute values |
| `Lookup Attribute POP` | Cross-reference attributes |

### Output

| Operator | Description |
|----------|-------------|
| `DMX Fixture POP` | Configure DMX lighting fixtures |
| `DMX Out POP` | Output to DMX universes |
| `File Out POP` | Export point data to files |

---

## Data Conversion

### SOP to POP

Convert existing SOP geometry into POPs:

```python
sop_to_pop = base.create(soptoPOP, 'sop_import')
sop_to_pop.par.sop = op('/project/geo/null_output')
```

The SOP to POP transfers:
- `P` stays `P`, `N` stays `N`
- `Cd` becomes `Color`, `uv` becomes `Tex`, `pscale` becomes `PointScale`, `width` becomes `LineWidth`
- Other attributes keep their names

### TOP to POP

Use texture data as point positions or attributes:

```python
top_to_pop = base.create(toptoPOP, 'texture_points')
top_to_pop.par.input0top = op('/project/noise1')   # the TOPs are a sequence
```

One point per pixel. By default RGB becomes `P`; the First RGBA Contains menu reads it as a depth map, height map
or custom attributes instead. Use a Lookup Texture POP to sample a TOP into attributes of existing points.

### POPs to other families

`poptoSOP`, `poptoCHOP`, `poptoDAT` and `poptoTOP` copy POP data to the CPU or into a texture. Stay in POPs when
you can: each conversion costs a GPU readback or upload.

### Rendering POPs

A POP renders like a SOP: put it inside a Geometry COMP with its render flag on. Or instance geometry on its points:

```python
geo = base.create(geometryCOMP, 'geo1')
geo.par.instancing = True
geo.par.instanceop = op('null_pop_output')
geo.par.instancetx = 'P(0)'            # attribute(component), as for SOPs
geo.par.instancety = 'P(1)'
geo.par.instancetz = 'P(2)'
```

---

## Performance Considerations

### GPU Memory

- Each attribute consumes VRAM per point
- `float3` position for 1M points ≈ 12MB
- `td_values` gives point and primitive counts; `td_perf` gives GPU cook times

### Optimal Patterns

1. **Minimize conversions**: Stay in POPs when possible
2. **Use feedback wisely**: Only update changed attributes
3. **Batch operations**: Chain multiple POPs before output
4. **Resolution matching**: Use consistent point counts in chains

### Debugging

- `td_values` on a POP gives its point and primitive counts
- Use an Analyze POP to check attribute ranges
- `td_view` shows the POP's viewer

---

## Complete Operator List

All 101 POP types in TouchDesigner 2025.32820, by the Python name `create()` takes:

**A-C:** `accumulatePOP`, `alembicinPOP`, `alembicoutPOP`, `analyzePOP`, `attributePOP`, `attributecombinePOP`,
`attributeconvertPOP`, `blendPOP`, `boxPOP`, `cachePOP`, `cacheblendPOP`, `cacheselectPOP`, `choptoPOP`, `circlePOP`,
`connectivityPOP`, `convertPOP`, `copyPOP`, `cplusplusPOP`, `curvePOP`

**D-F:** `dattoPOP`, `deletePOP`, `dimensionPOP`, `dmxfixturePOP`, `dmxoutPOP`, `engineoutPOP`, `extrudePOP`,
`facetPOP`, `feedbackPOP`, `fieldPOP`, `fileinPOP`, `fileoutPOP`, `forceradialPOP`

**G-L:** `glslPOP`, `glsladvancedPOP`, `glslcopyPOP`, `glslselectPOP`, `gridPOP`, `groupPOP`, `histogramPOP`,
`importselectPOP`, `inPOP`, `limitPOP`, `linePOP`, `linebreakPOP`, `linedividePOP`, `linemetricsPOP`,
`lineresamplePOP`, `linesmoothPOP`, `lookupattributePOP`, `lookupchannelPOP`, `lookuptexturePOP`

**M-P:** `mathPOP`, `mathcombinePOP`, `mathmixPOP`, `mergePOP`, `neighborPOP`, `noisePOP`, `normalPOP`,
`normalizePOP`, `nullPOP`, `oakselectPOP`, `outPOP`, `particlePOP`, `patternPOP`, `phaserPOP`, `planePOP`,
`pointPOP`, `pointfileinPOP`, `pointgeneratorPOP`, `polygonizePOP`, `primitivePOP`, `projectionPOP`, `proximityPOP`

**Q-S:** `quantizePOP`, `randomPOP`, `rayPOP`, `rectanglePOP`, `rerangePOP`, `revolvePOP`, `selectPOP`, `skinPOP`,
`skindeformPOP`, `soptoPOP`, `sortPOP`, `spherePOP`, `sprinklePOP`, `subdividePOP`, `switchPOP`

**T-Z:** `textPOP`, `texturemapPOP`, `topologyPOP`, `toptoPOP`, `torusPOP`, `tracePOP`, `trailPOP`, `transformPOP`,
`triangulatePOP`, `trigPOP`, `tubePOP`, `twistPOP`, `zedPOP`

Newer builds add more; `td_op` with `type` tells you whether a name exists in the running build.
