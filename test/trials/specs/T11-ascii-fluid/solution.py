"""Reference: a Select TOP of the fluid, then one GLSL TOP that draws a 5x5 glyph per cell."""

SIM_OUT = '/trials/T11_fluid_source/out'

# A brightness ramp from space to @, five rows each, top row first
GLYPHS = [
    ['.....', '.....', '.....', '.....', '.....'],
    ['.....', '.....', '.....', '.....', '..#..'],
    ['.....', '..#..', '.....', '..#..', '.....'],
    ['.....', '.....', '.###.', '.....', '.....'],
    ['.....', '.###.', '.....', '.###.', '.....'],
    ['..#..', '..#..', '#####', '..#..', '..#..'],
    ['#.#.#', '.###.', '#####', '.###.', '#.#.#'],
    ['.#.#.', '#####', '.#.#.', '#####', '.#.#.'],
    ['##..#', '##.#.', '..#..', '.#.##', '#..##'],
    ['.###.', '#...#', '#.###', '#.##.', '.####'],
]


def _bits(rows):
    return sum(1 << (r * 5 + c) for r, row in enumerate(rows) for c, ch in enumerate(row) if ch == '#')


SHADER = '''uniform float uTime;
out vec4 fragColor;
const float CELL = 12.0;
const int GLYPHS[10] = int[10](%s);

vec3 hue(float h) { return clamp(abs(mod(h * 6.0 + vec3(0.0, 4.0, 2.0), 6.0) - 3.0) - 1.0, 0.0, 1.0); }

void main()
{
    vec2 res = uTDOutputInfo.res.zw;
    vec2 px = vUV.st * res;
    vec2 cuv = (floor(px / CELL) + 0.5) * CELL / res;
    float lum = clamp(dot(texture(sTD2DInputs[0], cuv).rgb, vec3(0.299, 0.587, 0.114)), 0.0, 1.0);
    int gi = int(min(lum * 1.6, 0.999) * 10.0);
    vec2 f = fract(px / CELL);
    int col = int(floor(f.x * 7.0)) - 1;
    int row = int(floor((1.0 - f.y) * 7.0)) - 1;
    float on = 0.0;
    if (col >= 0 && col < 5 && row >= 0 && row < 5)
        on = float((GLYPHS[gi] >> (row * 5 + col)) & 1);
    vec3 c = hue(fract(0.55 * cuv.x + 0.25 * cuv.y + 0.6 * lum + 0.03 * uTime));
    fragColor = TDOutputSwizzle(vec4(c * on * (0.3 + lum), 1.0));
}
''' % ', '.join(str(_bits(g)) for g in GLYPHS)


def solve(root):
    sel = root.create(selectTOP, 'fluid')
    sel.par.top = SIM_OUT
    sel.nodeX, sel.nodeY = 0, 0
    g = root.create(glslTOP, 'ascii')
    g.inputConnectors[0].connect(sel)
    g.nodeX, g.nodeY = 300, 0
    g.par.pixeldat.eval().text = SHADER
    g.par.vec0name = 'uTime'
    g.par.vec0valuex.expr = 'absTime.seconds'
    out = root.create(nullTOP, 'out')
    out.inputConnectors[0].connect(g)
    out.nodeX, out.nodeY = 600, 0
    return None
