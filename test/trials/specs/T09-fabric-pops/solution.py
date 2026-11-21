"""The smallest thing check.py accepts, used only by `run.ts --validate`. It is not
cloth: a 20x20 grid rippled by time-driven noise, and a ramp standing in for a render."""


def solve(root):
    g = root.create(gridPOP, 'grid1')
    n = root.create(noisePOP, 'noise1')
    n.par.tz.expr = 'absTime.seconds'
    n.inputConnectors[0].connect(g)
    out = root.create(nullPOP, 'cloth')
    out.inputConnectors[0].connect(n)
    r = root.create(rampTOP, 'render_standin')
    for i, o in enumerate((g, n, out, r)):
        o.nodeX, o.nodeY = i * 200, 0
    return {}
