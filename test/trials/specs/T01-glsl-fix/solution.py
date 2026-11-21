"""Reference fix, used only by `run.ts --validate` to prove check.py can pass."""

FIXED = '''out vec4 fragColor;
void main()
{
    vec2 uv = vUV.st;
    vec3 col = vec3(uv.x, uv.y, 1.0 - uv.x);
    fragColor = TDOutputSwizzle(vec4(col, 1.0));
}
'''


def solve(root):
    root.op('shader').par.pixeldat.eval().text = FIXED
    return {}
