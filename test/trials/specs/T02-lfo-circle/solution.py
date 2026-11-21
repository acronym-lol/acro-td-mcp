"""Reference build, used only by `run.ts --validate` to prove check.py can pass."""


def solve(root):
    lfo = root.create(lfoCHOP, 'lfo1')
    an = root.create(analyzeCHOP, 'analyze1')
    an.par.function = 'maximum'
    an.inputConnectors[0].connect(lfo)
    c = root.create(circleTOP, 'circle1')
    c.par.radiusx.expr = "0.2 + 0.1 * op('analyze1')[0]"
    c.par.radiusy.expr = "0.2 + 0.1 * op('analyze1')[0]"
    for i, o in enumerate((lfo, an, c)):
        o.nodeX, o.nodeY = i * 200, 0
    return {}
