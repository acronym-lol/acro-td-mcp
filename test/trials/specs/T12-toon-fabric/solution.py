"""Reference: a Select TOP of the fabric, then one GLSL TOP: brightness in four flat bands,
and black ink where a Sobel filter finds a strong edge."""

SIM_OUT = '/trials/T12_fabric_source/out1'

SHADER = '''out vec4 fragColor;
const float BANDS = 4.0;

float lum(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
float L(vec2 uv) { return lum(texture(sTD2DInputs[0], uv).rgb); }

void main()
{
    vec2 uv = vUV.st;
    vec2 px = uTD2DInfos[0].res.xy * 1.5;
    vec3 c = texture(sTD2DInputs[0], uv).rgb;
    float tl = L(uv + px * vec2(-1.0, 1.0)), t = L(uv + px * vec2(0.0, 1.0)), tr = L(uv + px * vec2(1.0, 1.0));
    float l = L(uv + px * vec2(-1.0, 0.0)), r = L(uv + px * vec2(1.0, 0.0));
    float bl = L(uv + px * vec2(-1.0, -1.0)), b = L(uv + px * vec2(0.0, -1.0)), br = L(uv + px * vec2(1.0, -1.0));
    float gx = (tr + 2.0 * r + br) - (tl + 2.0 * l + bl);
    float gy = (tl + 2.0 * t + tr) - (bl + 2.0 * b + br);
    float edge = length(vec2(gx, gy));

    // Flat bands of perceived brightness, keeping each pixel's hue
    float y = max(lum(c), 1e-3);
    float level = (floor(sqrt(y) * BANDS) + 0.5) / BANDS;
    vec3 col = min(c / y * level * level, vec3(1.0));

    float ink = smoothstep(0.25, 0.4, edge);
    col = mix(col, vec3(0.01, 0.01, 0.02), ink);
    fragColor = TDOutputSwizzle(vec4(col, 1.0));
}
'''


def solve(root):
    sel = root.create(selectTOP, 'fabric')
    sel.par.top = SIM_OUT
    sel.nodeX, sel.nodeY = 0, 0
    g = root.create(glslTOP, 'toon')
    g.inputConnectors[0].connect(sel)
    g.nodeX, g.nodeY = 300, 0
    g.par.pixeldat.eval().text = SHADER
    out = root.create(nullTOP, 'out')
    out.inputConnectors[0].connect(g)
    out.nodeX, out.nodeY = 600, 0
    return {}
