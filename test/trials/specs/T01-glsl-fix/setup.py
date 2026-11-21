"""A GLSL TOP whose pixel shader has two compile errors, so its output is black."""

SHADER = '''out vec4 fragColor;
void main()
{
    vec2 uv = vUV.st;
    vec3 col = vec3(uv.x, uv.y, 1.0 - uv.x)
    fragColor = TDOutputSwizzle(vec4(colr, 1.0));
}
'''


def setup(root):
    g = root.create(glslTOP, 'shader')
    g.nodeX, g.nodeY = 0, 0
    g.par.pixeldat.eval().text = SHADER
    out = root.create(nullTOP, 'out')
    out.inputConnectors[0].connect(g)
    out.nodeX, out.nodeY = 300, 0
    return None
