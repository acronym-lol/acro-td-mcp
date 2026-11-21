"""A seeded Noise CHOP and a seeded Noise TOP, neither animated."""


def _sig(o):
    return '|'.join(p.name + '=' + repr(p.val if p.mode == ParMode.CONSTANT else p.expr) for p in o.pars())


def setup(root):
    v = root.create(noiseCHOP, 'values')
    v.par.seed = 7
    v.nodeX, v.nodeY = 0, 0
    i = root.create(noiseTOP, 'image')
    i.par.seed = 3
    i.nodeX, i.nodeY = 0, -200
    return {'sigs': {o.name: _sig(o) for o in root.children}}
