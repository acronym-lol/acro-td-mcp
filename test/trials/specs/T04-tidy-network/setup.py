"""Twelve wired operators, plus a GLSL TOP's three docked DATs, all at (0, 0)."""

OPS = [
    (noiseTOP, 'noise1'), (rampTOP, 'ramp1'), (levelTOP, 'level1'), (compositeTOP, 'comp1'),
    (blurTOP, 'blur1'), (glslTOP, 'glsl1'), (nullTOP, 'out1'),
    (lfoCHOP, 'lfo1'), (mathCHOP, 'math1'), (nullCHOP, 'chopout1'),
    (textDAT, 'notes'), (tableDAT, 'config'),
]
WIRES = [  # (source, destination, input index)
    ('noise1', 'level1', 0), ('level1', 'comp1', 0), ('ramp1', 'comp1', 1), ('comp1', 'blur1', 0),
    ('blur1', 'glsl1', 0), ('glsl1', 'out1', 0), ('lfo1', 'math1', 0), ('math1', 'chopout1', 0),
]


def setup(root):
    for kind, name in OPS:
        root.create(kind, name)
    for src, dst, i in WIRES:
        root.op(dst).inputConnectors[i].connect(root.op(src))
    for o in root.children:
        o.nodeX, o.nodeY = 0, 0
    docks = {d.name: d.dock.name for d in root.children if d.dock is not None}
    return {'names': sorted(o.name for o in root.children), 'wires': WIRES, 'docks': docks}
