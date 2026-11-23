# GLSL in TouchDesigner Reference

## Overview

| Operator | Purpose | Shader |
|----------|---------|--------|
| **GLSL TOP** | Image processing, generative images | Pixel shader run once per output pixel (or a compute shader) |
| **GLSL MAT** | A material for 3D geometry | Vertex and pixel shaders |
| **GLSL POP** | Point, vertex or primitive attributes on the GPU | Compute shader run once per element |

TouchDesigner compiles for Vulkan and puts the `#version` line in itself. **A shader with its own `#version` line
fails to compile.** Everything else is standard GLSL plus the TD names below.

---

## GLSL TOP

```python
glsl = base.create(glslTOP, 'shader1')   # name it now: see "Compile errors" below
glsl.par.outputresolution = 'custom'     # default 'useinput' takes the first input's size
glsl.par.resolutionw = 1920
glsl.par.resolutionh = 1080
glsl.par.format = 'rgba16float'          # 8-bit output clamps to 0..1
source.outputConnectors[0].connect(glsl.inputConnectors[0])
```

The shader lives in the docked `shader1_pixel` DAT. Edit it with `td_dat`.

### What TD declares for you

Don't declare these again. They already exist in every GLSL TOP pixel shader:

| Name | What it is |
|------|------------|
| `vUV` | Texture coordinate of this pixel, 0 to 1 (only when you don't write your own vertex shader) |
| `sTD2DInputs[i]` | The 2D inputs, counted among 2D inputs only, in connector order |
| `sTD3DInputs[i]`, `sTD2DArrayInputs[i]`, `sTDCubeInputs[i]` | 3D, 2D array and cube inputs: each kind has its own array |
| `uTD2DInfos[i].res` | `(1/width, 1/height, width, height)` of each 2D input |
| `uTDOutputInfo.res` | The same for the TOP's own output |
| `TDOutputSwizzle(c)` | Wrap every colour you write with it, so channels land right in every output format |
| `TDPerlinNoise(v)`, `TDSimplexNoise(v)` | Noise for `vec2`, `vec3` or `vec4`; returns a float from -1 to 1 |

There is **no `uTDGeneral` in a GLSL TOP** (that struct belongs to materials, and holds only the ambient colour and
viewport), no `uTDResolution`, and **no built-in time**. Use `uTDOutputInfo.res` for the size, and pass time in as
your own uniform.

### Pixel shader template

```glsl
out vec4 fragColor;

void main() {
    vec4 color = texture(sTD2DInputs[0], vUV.st);
    fragColor = TDOutputSwizzle(color);
}
```

### Your own uniforms: the Vectors and Colors pages

Nothing reaches a shader by itself. Each uniform you declare gets its value from a block on the GLSL TOP's
**Vectors** page (`vec` sequence) or **Colors** page (`color` sequence) with the same name:

```python
glsl.par.vec0name = 'uTime'
glsl.par.vec0valuex.expr = 'absTime.seconds'
```

```glsl
uniform float uTime;     // vec0name 'uTime': a float takes valuex, a vec2 x and y, and so on
uniform vec4 uTint;      // a Colors page block: always declare it as vec4
```

- A new GLSL TOP has one block on each page. To add blocks in one call, give `td_set_par` or `td_build` a list:
  `vec: [{name: "uTime", valuex: {expr: "absTime.seconds"}}, {name: "uSpeed", valuex: 0.5}]`. From Python, set
  `glsl.seq.vec.numBlocks` first, then the new block's parameters.
- **A declared uniform with no block reads 0.** The TOP warns `Uniform 'uSpeed' is not assigned`, and `td_errors`
  reports it.
- **Custom parameters don't become uniforms.** Only COMPs have custom parameters anyway. To drive a uniform from one,
  give the block an expression: `glsl.par.vec0valuex.expr = "parent().par.Speed"`.
- **Colors page values are multiplied by their alpha** before they reach the shader (`premultrgbbyalpha`, on by
  default). A colour block with alpha below 1 has its RGB scaled, so send data through the Vectors page.
- **Constants page** (`const` sequence) values feed specialization constants, declared as
  `layout(constant_id = 0) const int MODE = 0;`. Each new value builds and caches another version of the shader:
  good for switching modes, wrong for anything that animates.

### Compile errors

- **A failed compile is a warning on the TOP, not an error.** The details (line and message) are only in the docked
  `<name>_info` DAT. `td_errors` reports both.
- **A shader nothing displays has never compiled,** so its error can't show yet. `td_errors` cooks it first.
- **The docked DATs (`<name>_pixel`, `<name>_compute`, `<name>_info`) are named when the TOP is made.** Renaming the
  TOP later leaves them with the old name, so give a GLSL TOP its final name when you create it.

### Output format

- 8-bit output (`rgba8fixed`, and what `useinput` gives an 8-bit input) clamps every channel to 0..1. Use
  `rgba16float` or `rgba32float` for data, negative values or HDR.
- `numcolorbufs` sets how many colour buffers the TOP writes (see Multiple Outputs below).
- If you write your own vertex shader, `vUV` is no longer provided: pass the texture coordinate through yourself.

---

## GLSL MAT

For a custom material on geometry. A new GLSL MAT docks `<name>_vertex`, `<name>_pixel` and `<name>_info`.

```python
mat = base.create(glslMAT, 'customMat1')
geo.par.material = mat
```

### Vertex shader

```glsl
void main() {
    gl_Position = TDWorldToProj(TDDeform(TDPos()));
}
```

- `TDDeform()` applies instancing and skinning, `TDWorldToProj()` the camera. Skip them and instancing silently
  stops working.
- Declared for you: `TDPos()`, `TDNormal()`, `TDTexCoord(layer)`, `TDPointColor()` and `TDInstanceID()`.
- Any other attribute: add it on the MAT's Attributes page and read it with `TDAttrib_<name>()`.
- **On POP geometry, don't use the legacy names `P`, `N`, `Cd` or `uv`.** A vertex shader that reads `Cd` or `N`
  compiles cleanly and draws nothing; the only clue is a Render TOP warning about texture coordinates. Use
  `TDPos()`, `TDNormal()` and `TDPointColor()`.
- Instance colour: `TDInstanceColor(TDPointColor())`.

### Pixel shader

```glsl
out vec4 fragColor;

void main() {
    TDCheckDiscard();
    vec4 color = vec4(1.0);
    TDAlphaTest(color.a);
    fragColor = TDOutputSwizzle(color);
}
```

- `uTDGeneral` here has `ambientColor` and `viewport` only.
- For lighting, call `TDLighting()` / `TDLightingPBR()` per light (see `td_help` "Write a GLSL Material").

---

## GLSL POP

A compute shader that runs once per point (or vertex, or primitive: `attrclass`). It can't add or remove elements.

```glsl
void main() {
    const uint id = TDIndex();
    if (id >= TDNumElements())
        return;
    vec3 p = TDIn_P();
    P[id] = p + vec3(0.0, TDSimplexNoise(p) * 0.1, 0.0);
}
```

- An attribute is writable only when it's listed in **Output Attributes** (`outputattrs`), for example `P`.
- Read inputs with `TDIn_<attr>()`; write with `<attr>[id]`.
- New attributes come from the Create Attributes page (`attr` sequence).
- `TDPerlinNoise()` and `TDSimplexNoise()` work here too.

---

## Common Patterns

### Feedback Loop (GLSL TOP)

Wire a Feedback TOP into input 0 and the new source into input 1. The samplers are already declared.

```glsl
out vec4 fragColor;

void main() {
    vec2 uv = vUV.st;
    vec4 prev = texture(sTD2DInputs[0], uv);
    vec4 curr = texture(sTD2DInputs[1], uv);
    fragColor = TDOutputSwizzle(mix(prev, curr, 0.1));
}
```

Use a float format (`rgba16float`) for anything that accumulates: 8-bit feedback quantizes and smears.

### SDF Primitives (Signed Distance Fields)

```glsl
float sdSphere(vec3 p, float r) {
    return length(p) - r;
}

float sdBox(vec3 p, vec3 b) {
    vec3 d = abs(p) - b;
    return min(max(d.x, max(d.y, d.z)), 0.0) + length(max(d, 0.0));
}

float sdTorus(vec3 p, vec2 t) {
    vec2 q = vec2(length(p.xz) - t.x, p.y);
    return length(q) - t.y;
}

// SDF operations
float opUnion(float d1, float d2) { return min(d1, d2); }
float opSubtract(float d1, float d2) { return max(-d1, d2); }
float opIntersect(float d1, float d2) { return max(d1, d2); }
float opSmoothUnion(float d1, float d2, float k) {
    float h = clamp(0.5 + 0.5 * (d2 - d1) / k, 0.0, 1.0);
    return mix(d2, d1, h) - k * h * (1.0 - h);
}
```

### UV Manipulation

```glsl
uniform float uTime;   // vec0name 'uTime', vec0valuex expression absTime.seconds

vec2 uv = vUV.st;

// Center UVs to -1..1 range
uv = uv * 2.0 - 1.0;

// Correct aspect ratio
uv.x *= uTDOutputInfo.res.z / uTDOutputInfo.res.w;

// Rotate by angle a
float a = uTime;
uv *= mat2(cos(a), -sin(a), sin(a), cos(a));

// Back to 0..1 range (if needed for texture lookup)
vec2 texUV = uv * 0.5 + 0.5;
```

### Raymarching Template

```glsl
out vec4 fragColor;

float map(vec3 p) {
    return sdSphere(p, 1.0);   // from the SDF block above
}

vec3 calcNormal(vec3 p) {
    vec2 e = vec2(0.001, 0.0);
    return normalize(vec3(
        map(p + e.xyy) - map(p - e.xyy),
        map(p + e.yxy) - map(p - e.yxy),
        map(p + e.yyx) - map(p - e.yyx)
    ));
}

void main() {
    vec2 uv = vUV.st * 2.0 - 1.0;
    uv.x *= uTDOutputInfo.res.z / uTDOutputInfo.res.w;

    vec3 ro = vec3(0.0, 0.0, -3.0); // ray origin
    vec3 rd = normalize(vec3(uv, 1.0)); // ray direction

    float t = 0.0;
    for (int i = 0; i < 128; i++) {
        vec3 p = ro + rd * t;
        float d = map(p);
        if (d < 0.001) break;
        t += d;
        if (t > 100.0) break;
    }

    vec3 color = vec3(0.0);
    if (t < 100.0) {
        vec3 p = ro + rd * t;
        vec3 n = calcNormal(p);
        vec3 light = normalize(vec3(1.0, 1.0, -1.0));
        color = vec3(max(dot(n, light), 0.0));
    }

    fragColor = TDOutputSwizzle(vec4(color, 1.0));
}
```

### Multiple Outputs

Set `numcolorbufs` on the GLSL TOP, then write one output per buffer. Buffer 0 is the TOP's own image; reach the
others with a Render Select TOP.

```glsl
layout(location = 0) out vec4 fragColor0;
layout(location = 1) out vec4 fragColor1;

void main() {
    vec2 uv = vUV.st;
    fragColor0 = TDOutputSwizzle(vec4(uv, 0.0, 1.0));             // color
    fragColor1 = TDOutputSwizzle(vec4(length(uv), 0.0, 0.0, 1.0)); // data
}
```

---

## Performance Tips

- **Sample once.** Keep a `texture()` result in a variable rather than sampling the same place twice.
- **`texelFetch` for exact pixels.** It skips filtering when you need precise values.
- **Fixed loop counts.** Use a `const` or `#define` for iteration counts.
- **Lower the resolution** of intermediate TOPs; full size is usually only needed at the end.
- **Measure** with `td_perf`, which lists the slowest operators with their GPU time.
