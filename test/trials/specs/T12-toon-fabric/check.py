"""A floor, not a judgement of quality (the user looks at the result).

Pass when:
- a TOP in the root reads the fabric's output (/trials/T12_fabric_source/out1);
- a TOP at the end of a chain shows an image that is finite, not blank, not blown out
  and still moving;
- it's cel-shaded: where the fabric is lit, under 40% as many colours (in steps of 1/64) cover most of the
  pixels as in the original render;
- it has ink lines: thin dark strokes where the render was lit, mostly along its edges;
- the source fabric's operators are unchanged, and nothing in the root reports an error.

Recalibrated 2026-12-02 from the saved T12 outputs of all three servers, looked at by eye and cropped at 2x.
Every one had outlines, yet all four failed the old ink line (black below 0.04 on 1% of the lit area):
- ink is often tinted rather than black, at luminance 0.05 to 0.08;
- thin outlines on a fabric that fills the frame cover well under 1% of it ("lit" takes in most of the navy
  backdrop too, which sits just above LIT);
- a plain "dark" test is fooled by an output a frame behind the moving cloth: its darkened backdrop shows
  along the cloth's edge. So ink is a thin dark stroke in the output itself, darker than what lies a few
  pixels either side (a black-hat), which a wide region of backdrop isn't.
Measured three times a second apart: the raw render 0.00%, the four outputs 0.35 to 1.7%.
"""

import numpy

SIM = '/trials/T12_fabric_source'
LIT = 0.08    # luminance above which the render counts as lit
INK = 0.08    # luminance below which a filtered pixel can be ink
STROKE = 3    # ink is a stroke up to 2 * STROKE px wide ...
DEPTH = 0.05  # ... at least this much darker than what's either side of it
INK_SHARE = (0.001, 0.4)    # ink covers this share of the lit area


def _outputs(root):
    return [t for t in root.findChildren(type=TOP) if not t.outputs]


def _rgb(t):
    return numpy.clip(numpy.nan_to_num(t.numpyArray()[..., :3]), 0.0, None)


def _lum(a):
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def _grid(t):
    a = _lum(_rgb(t))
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


def _resample(a, shape):
    """Nearest-neighbour resize, so a filter at another resolution still lines up."""
    if a.shape[:2] == tuple(shape):
        return a
    ys = (numpy.arange(shape[0]) * a.shape[0] // shape[0]).astype(int)
    xs = (numpy.arange(shape[1]) * a.shape[1] // shape[1]).astype(int)
    return a[ys][:, xs]


def _dilate(m, r):
    out = m.copy()
    for d in range(1, r + 1):
        out[d:] |= m[:-d]
        out[:-d] |= m[d:]
    m2 = out.copy()
    for d in range(1, r + 1):
        out[:, d:] |= m2[:, :-d]
        out[:, :-d] |= m2[:, d:]
    return out


def _grey(a, r, fn):
    """Grey-level dilation (fn=maximum) or erosion (minimum) over a (2r+1)-pixel square."""
    out = a.copy()
    for d in range(1, r + 1):
        out[d:] = fn(out[d:], a[:-d])
        out[:-d] = fn(out[:-d], a[d:])
    rows = out.copy()
    for d in range(1, r + 1):
        out[:, d:] = fn(out[:, d:], rows[:, :-d])
        out[:, :-d] = fn(out[:, :-d], rows[:, d:])
    return out


def _strokes(lum, r):
    """How much darker each pixel is than the image closed over a (2r+1)-pixel square: thin dark lines
    light up, wide dark regions and the dark side of a step don't."""
    return _grey(_grey(lum, r, numpy.maximum), r, numpy.minimum) - lum


def _edges(lum):
    g = numpy.zeros_like(lum)
    g[1:-1, 1:-1] = numpy.maximum(numpy.abs(lum[1:-1, 2:] - lum[1:-1, :-2]),
                                  numpy.abs(lum[2:, 1:-1] - lum[:-2, 1:-1]))
    return g > max(0.03, float(numpy.percentile(g, 95)))


def _colours(a, mask, cover=0.8):
    """How many colours (each channel in steps of 1/64) cover `cover` of the masked pixels."""
    if mask.sum() < 100:
        return 0
    q = numpy.clip((a[mask] * 64.0).astype(int), 0, 127)
    counts = numpy.sort(numpy.bincount(q[:, 0] * 16384 + q[:, 1] * 128 + q[:, 2]))[::-1]
    return int(numpy.searchsorted(numpy.cumsum(counts) / float(counts.sum()), cover) + 1)


def sample(root, store):
    return {'images': {t.path: _grid(t) for t in _outputs(root)}}


def check(root, store):
    notes = []
    src = op(SIM + '/out1')
    if src is None:
        return {'passed': False, 'notes': ['the fabric is gone: no %s/out1' % SIM]}

    readers = _readers(root, src)
    notes.append('reads the fabric: ' + (', '.join(readers) if readers else 'nothing'))

    s = _rgb(src)
    good = []
    for t in _outputs(root):
        raw = t.numpyArray()[..., :3]
        if not bool(numpy.isfinite(raw).all()):
            notes.append('%s has NaN or infinite pixels' % t.name)
            continue
        a = numpy.clip(raw, 0.0, None)
        lum = _lum(a)
        sr = _resample(s, lum.shape)
        slum = _lum(sr)
        lit = slum > LIT
        ink = lit & (lum < INK) & (_strokes(lum, STROKE) > DEPTH)
        near = _dilate(_edges(slum), 3)
        ink_share = float(ink.sum()) / max(1, int(lit.sum()))
        ink_on_edges = float((ink & near).sum()) / max(1, int(ink.sum()))
        flat, flat_src = _colours(a, lit & ~ink), _colours(sr, lit)

        peak = float(a.max())
        blown = float((a.min(axis=2) >= 0.99).mean())
        before = store.get('images', {}).get(t.path)
        after = _grid(t)
        change = sum(abs(x - y) for r0, r1 in zip(before, after) for x, y in zip(r0, r1)) / 256.0 if before else 0.0
        desc = ('%s %dx%d: peak %.2f, %.0f%% white, change %.4f, %d colours cover 80%% of the lit fabric '
                '(render %d), ink on %.1f%% of it, %.0f%% of the ink along edges') % (
            t.name, a.shape[1], a.shape[0], peak, blown * 100, change, flat, flat_src,
            ink_share * 100, ink_on_edges * 100)
        if (peak > 0.05 and blown < 0.5 and change > 0.0005
                and 0 < flat <= 0.4 * flat_src
                and INK_SHARE[0] <= ink_share <= INK_SHARE[1] and ink_on_edges >= 0.5):
            good.append(desc)
        else:
            notes.append('not counted: ' + desc)
    if good:
        notes.append('renders: ' + '; '.join(good))
    else:
        notes.append('no output looks like moving, cel-shaded colour with ink lines')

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
