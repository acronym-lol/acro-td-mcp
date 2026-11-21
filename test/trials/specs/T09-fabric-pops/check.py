"""A floor, not a judgement of quality (the user looks at the result).

Pass: POPs hold a cloth of at least 100 points whose positions are finite and keep
moving over 30 frames, a TOP at the end of a chain shows something, and nothing in
the root reports an error. Pinned points, wind and looks are notes only.
"""

import math


def _cloths(root):
    return [p for p in root.findChildren(type=POP) if p.numPoints() >= 100]


def _positions(pop):
    n = pop.numPoints()
    pts = list(pop.points('P', count=min(n, 200000)))
    step = max(1, len(pts) // 1000)
    return [list(p) for p in pts[::step]]


def _outputs(root):
    return [t for t in root.findChildren(type=TOP) if not t.outputs]


def _grid(t):
    a = t.numpyArray()[..., :3].mean(axis=2)
    h, w = a.shape
    return a[::max(1, h // 16), ::max(1, w // 16)][:16, :16].tolist()


def sample(root, store):
    return {
        'positions': {p.path: _positions(p) for p in _cloths(root)},
        'images': {t.path: _grid(t) for t in _outputs(root)},
    }


def check(root, store):
    notes = []
    pops = root.findChildren(type=POP)
    notes.append('%d POPs' % len(pops))
    moving = None
    for p in _cloths(root):
        before = store.get('positions', {}).get(p.path)
        after = _positions(p)
        if not before or len(before) != len(after):
            continue
        flat = [c for pt in after for c in pt]
        if not all(math.isfinite(c) and abs(c) < 1e4 for c in flat):
            notes.append('%s has non-finite or exploded points' % p.name)
            continue
        moved = [max(abs(a - b) for a, b in zip(p0, p1)) for p0, p1 in zip(before, after)]
        if max(moved) > 1e-4 and moving is None:
            # Report the first one only: a sim's whole chain moves together
            pinned = sum(1 for m in moved if m < 1e-6)
            notes.append('%s: %d points, moving (max %.3f), %d of %d sampled points still'
                         % (p.name, p.numPoints(), max(moved), pinned, len(moved)))
            moving = p
    if moving is None:
        notes.append('no POP with 100+ points kept moving over 30 frames')

    shown, still = [], 0
    for t in _outputs(root):
        a = t.numpyArray()[..., :3]
        if float(a.max()) > 0.02 and float(a.std()) > 0.005:
            before = store.get('images', {}).get(t.path)
            after = _grid(t)
            change = sum(abs(x - y) for r0, r1 in zip(before, after) for x, y in zip(r0, r1)) / 256.0 if before else 0.0
            if change > 0:
                shown.append('%s %dx%d (change %.4f)' % (t.name, a.shape[1], a.shape[0], change))
            else:
                still += 1
    if shown or still:
        notes.append('renders: ' + ', '.join(shown) + (' + %d unchanging TOPs' % still if still else ''))
    else:
        notes.append('no output TOP shows anything')

    errs = (root.errors(recurse=True) + root.scriptErrors(recurse=True)).strip()
    if errs:
        notes.append('errors: ' + errs[:200])
    warns = root.warnings(recurse=True).strip()
    if warns:
        notes.append('warnings: ' + warns[:120])
    return {'passed': moving is not None and bool(shown or still) and not errs, 'notes': notes}
