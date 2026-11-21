"""Reference build, used only by `run.ts --validate` to prove check.py can pass."""


def solve(root):
    dot = root.create(circleTOP, 'dot')
    dot.par.radiusx = dot.par.radiusy = 0.05
    dot.par.centerx.expr = 'math.sin(absTime.seconds * 2) * 0.3'
    dot.par.centery.expr = 'math.cos(absTime.seconds * 3) * 0.3'
    fb = root.create(feedbackTOP, 'feedback1')
    fb.inputConnectors[0].connect(dot)
    fade = root.create(levelTOP, 'fade')
    fade.par.opacity = 0.95
    fade.inputConnectors[0].connect(fb)
    comp = root.create(compositeTOP, 'comp1')
    comp.par.operand = 'add'
    comp.inputConnectors[0].connect(dot)
    comp.inputConnectors[1].connect(fade)
    fb.par.top = comp
    out = root.create(nullTOP, 'out1')
    out.inputConnectors[0].connect(comp)
    for i, o in enumerate((dot, fb, fade, comp, out)):
        o.nodeX, o.nodeY = i * 200, 0
    return {}
