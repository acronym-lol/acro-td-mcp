"""Pass: a Feedback TOP closes a loop inside the root, and the loop's image is
neither blank nor saturated and changes over 20 frames; no errors."""


def _downstream(o):
    seen, todo = set(), [o]
    while todo:
        cur = todo.pop()
        for c in cur.outputConnectors:
            for d in c.connections:
                if d.owner.path not in seen:
                    seen.add(d.owner.path)
                    todo.append(d.owner)
    return seen


def _loops(root):
    """(feedback TOP, the TOP it reads) pairs where that TOP is downstream of it."""
    out = []
    for fb in root.findChildren(type=feedbackTOP):
        target = fb.par.top.eval()
        if target is not None and target.path in _downstream(fb):
            out.append((fb, target))
    return out


def _grid(t):
    a = t.numpyArray()[..., :3].mean(axis=2)
    h, w = a.shape
    return a[::max(1, h // 16), ::max(1, w // 16)][:16, :16].tolist()


def sample(root, store):
    return {'grids': {t.path: _grid(t) for _, t in _loops(root)}}


def check(root, store):
    loops = _loops(root)
    if not loops:
        return {'passed': False, 'notes': ['no Feedback TOP whose target is downstream of it']}
    notes = []
    ok = False
    for fb, t in loops:
        a = t.numpyArray()[..., :3]
        peak, mean = float(a.max()), float(a.mean())
        before = store.get('grids', {}).get(t.path)
        after = _grid(t)
        change = 0.0
        if before:
            change = sum(abs(x - y) for r0, r1 in zip(before, after) for x, y in zip(r0, r1)) / 256.0
        notes.append('%s -> %s: peak %.2f, mean %.2f, change %.4f' % (fb.name, t.name, peak, mean, change))
        if peak > 0.05 and mean < 0.9 and change > 0.0005:
            ok = True
    errs = (root.errors(recurse=True) + root.scriptErrors(recurse=True)).strip()
    if errs:
        notes.append('errors: ' + errs[:200])
    return {'passed': ok and not errs, 'notes': notes}
