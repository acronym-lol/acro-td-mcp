"""A Noise TOP, a Level TOP with its brightness raised, a stopped Timer CHOP, and a
custom Fade parameter on the root."""


def setup(root):
    page = root.appendCustomPage('Controls')
    fade = page.appendFloat('Fade')[0]
    fade.default = 0.5
    fade.val = 0.5

    n = root.create(noiseTOP, 'noise1')
    n.nodeX, n.nodeY = 0, 0
    lv = root.create(levelTOP, 'level1')
    lv.inputConnectors[0].connect(n)
    lv.nodeX, lv.nodeY = 200, 0
    lv.par.brightness1 = 3
    t = root.create(timerCHOP, 'timer1')
    t.par.length = 600
    t.nodeX, t.nodeY = 0, -200
    return None
