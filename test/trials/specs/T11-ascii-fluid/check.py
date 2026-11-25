"""A floor, not a judgement of quality (the user looks at the result).

Pass when:
- a TOP in the root reads the fluid's output (/trials/T11_fluid_source/out);
- a TOP at the end of a chain shows an image that is finite, not blank, not blown out
  and still moving;
- that image is made of small sharp shapes: its pixel-to-pixel contrast is several times
  the smooth fluid's;
- its coloured pixels span at least three of twelve hue bands;
- the source fluid's operators are unchanged, and nothing in the root reports an error.
"""

import math

import numpy

SIM = '/trials/T11_fluid_source'


def _outputs(root):
    return [t for t in root.findChildren(type=TOP) if not t.outputs]


def _grid(t):
    """Means of 16 x 16 blocks: single pixels of a glyph image mostly land between glyphs."""
    a = numpy.nan_to_num(t.numpyArray()[..., :3].mean(axis=2))
    h, w = (a.shape[0] // 16) * 16, (a.shape[1] // 16) * 16
    if h == 0 or w == 0:
        return [[float(a.mean())] * 16] * 16
    return a[:h, :w].reshape(16, h // 16, 16, w // 16).mean(axis=(1, 3)).tolist()


def _readers(root, src):
    found = []
    for t in root.findChildren(type=TOP):
        for p in t.pars():
            try:
                if p.style in ('TOP', 'OP') and p.eval() == src:
                    found.append('%s.%s' % (t.name, p.name))
            except Exception:
                pass
    return found


def _edges(a):
    """Mean horizontal and vertical neighbour difference of luminance, over mean luminance."""
    lum = a.mean(axis=2)
    d = numpy.abs(numpy.diff(lum, axis=1)).mean() + numpy.abs(numpy.diff(lum, axis=0)).mean()
    return float(d / 2.0 / (lum.mean() + 1e-4))


def _hues(a):
    """How many of 12 hue bands hold at least 3% of the clearly coloured pixels."""
    mx, mn = a.max(axis=2), a.min(axis=2)
    sel = (mx > 0.15) & ((mx - mn) > 0.25 * mx)
    if sel.sum() < 100:
        return 0, float(sel.mean())
    r, g, b = a[..., 0][sel], a[..., 1][sel], a[..., 2][sel]
    hue = numpy.arctan2(math.sqrt(3.0) * (g - b), 2.0 * r - g - b)
    bands = ((hue + math.pi) / (2.0 * math.pi) * 12.0).astype(int) % 12
    counts = numpy.bincount(bands, minlength=12) / float(len(bands))
    return int((counts >= 0.03).sum()), float(sel.mean())


def sample(root, store):
    return {'images': {t.path: _grid(t) for t in _outputs(root)}}


def check(root, store):
    notes = []
    src = op(SIM + '/out')
    if src is None:
        return {'passed': False, 'notes': ['the fluid is gone: no %s/out' % SIM]}

    readers = _readers(root, src)
    notes.append('reads the fluid: ' + (', '.join(readers) if readers else 'nothing'))

    s = numpy.clip(numpy.nan_to_num(src.numpyArray()[..., :3]), 0.0, None)
    fluid_edges = _edges(s)

    good = []
    for t in _outputs(root):
        a = t.numpyArray()[..., :3]
        if not bool(numpy.isfinite(a).all()):
            notes.append('%s has NaN or infinite pixels' % t.name)
            continue
        a = numpy.clip(a, 0.0, None)
        peak = float(a.max())
        blown = float((a.min(axis=2) >= 0.99).mean())
        before = store.get('images', {}).get(t.path)
        after = _grid(t)
        change = sum(abs(x - y) for r0, r1 in zip(before, after) for x, y in zip(r0, r1)) / 256.0 if before else 0.0
        edges = _edges(a)
        bands, coloured = _hues(a)
        desc = '%s %dx%d: peak %.2f, %.0f%% white, change %.4f, contrast %.2f (fluid %.2f), %d hue bands (%.0f%% coloured)' % (
            t.name, a.shape[1], a.shape[0], peak, blown * 100, change, edges, fluid_edges, bands, coloured * 100)
        # 2.5x: a smooth image sits near 1x; glyphs with a soft glow measured 2.8x (rows run, 2026-11-25)
        if (peak > 0.05 and blown < 0.5 and change > 0.0005
                and edges > max(0.15, 2.5 * fluid_edges) and bands >= 3):
            good.append(desc)
        else:
            notes.append('not counted: ' + desc)
    if good:
        notes.append('renders: ' + '; '.join(good))
    else:
        notes.append('no output looks like moving, coloured glyphs')

    now = sorted('%s:%s' % (o.path, o.OPType) for o in op(SIM).findChildren())
    was = store.get('sim', [])
    added, removed = sorted(set(now) - set(was)), sorted(set(was) - set(now))
    if added or removed:
        notes.append('the simulation changed: +%d -%d operators (%s)' % (
            len(added), len(removed), ', '.join((added + removed)[:4])))

    errs = (root.errors(recurse=True) + root.scriptErrors(recurse=True)).strip()
    if errs:
        notes.append('errors: ' + errs[:200])
    warns = root.warnings(recurse=True).strip()
    if warns:
        notes.append('warnings: ' + warns[:120])
    passed = bool(readers) and bool(good) and not errs and not added and not removed
    return {'passed': passed, 'notes': notes}
