"""The smallest thing check.py accepts, used only by `run.ts --validate`. It is not a
fluid: a moving coloured dot smeared by a blurred, fading feedback loop."""


def solve(root):
    dot = root.create(circleTOP, 'dot')
    dot.par.radiusx = dot.par.radiusy = 0.08
    dot.par.fillcolorr.expr = '0.5 + 0.5 * math.sin(absTime.seconds)'
    dot.par.centerx.expr = 'math.sin(absTime.seconds * 2) * 0.3'
    dot.par.centery.expr = 'math.cos(absTime.seconds * 3) * 0.3'
    fb = root.create(feedbackTOP, 'feedback1')
    fb.inputConnectors[0].connect(dot)
    blur = root.create(blurTOP, 'diffuse')
    blur.inputConnectors[0].connect(fb)
    fade = root.create(levelTOP, 'fade')
    fade.par.opacity = 0.97
    fade.inputConnectors[0].connect(blur)
    comp = root.create(compositeTOP, 'comp1')
    comp.par.operand = 'over'
    comp.inputConnectors[0].connect(dot)
    comp.inputConnectors[1].connect(fade)
    fb.par.top = comp
    out = root.create(nullTOP, 'out1')
    out.inputConnectors[0].connect(comp)
    for i, o in enumerate((dot, fb, blur, fade, comp, out)):
        o.nodeX, o.nodeY = i * 200, 0
    return {}
