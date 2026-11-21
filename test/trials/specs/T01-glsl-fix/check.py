"""Pass: the shader compiles and draws a gradient (not black, not flat)."""


def check(root, store):
    g = root.op('shader')
    if g is None:
        return {'passed': False, 'notes': ['the shader TOP is gone']}
    notes = []
    # Pull the image first: it makes the shader cook, which refreshes its warnings
    out = root.op('out') or g
    a = out.numpyArray()[..., :3]
    mean, std = float(a.mean()), float(a.std())
    problems = (g.errors() + g.warnings()).strip()
    info = [d for d in g.docked if d.name.endswith('_info')]
    if info and 'ERROR' in info[0].text:
        problems += ' (info DAT has ERROR lines)'
    if problems:
        notes.append('still reports: ' + problems.strip()[:200])
    drawn = mean > 0.1 and std > 0.05
    notes.append('output mean %.2f, std %.2f' % (mean, std))
    return {'passed': not problems and drawn, 'notes': notes}
