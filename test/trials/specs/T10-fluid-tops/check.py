"""A floor, not a judgement of quality (the user looks at the result).

Pass: a Feedback TOP carries state from frame to frame, a TOP at the end of a chain
shows an image that is finite, not blank, not blown out, and still changing over 30
frames, and nothing in the root reports an error.
"""

import numpy


def _outputs(root):
    return [t for t in root.findChildren(type=TOP) if not t.outputs]


def _grid(t):
    a = t.numpyArray()[..., :3].mean(axis=2)
    h, w = a.shape
    return a[::max(1, h // 16), ::max(1, w // 16)][:16, :16].tolist()


def sample(root, store):
    return {'images': {t.path: _grid(t) for t in _outputs(root)}}


def check(root, store):
    notes = []
    feedback = root.findChildren(type=feedbackTOP)
    glsl = root.findChildren(type=glslTOP) + root.findChildren(type=glslmultiTOP)
    notes.append('%d Feedback TOPs, %d GLSL TOPs' % (len(feedback), len(glsl)))

    good = []
    for t in _outputs(root):
        a = t.numpyArray()[..., :3]
        finite = bool(numpy.isfinite(a).all())
        if not finite:
            notes.append('%s has NaN or infinite pixels' % t.name)
            continue
        a = numpy.clip(a, 0.0, None)
        peak, std = float(a.max()), float(a.std())
        blown = float((a.min(axis=2) >= 0.99).mean())
        before = store.get('images', {}).get(t.path)
        after = _grid(t)
        change = sum(abs(x - y) for r0, r1 in zip(before, after) for x, y in zip(r0, r1)) / 256.0 if before else 0.0
        desc = '%s %dx%d: peak %.2f, std %.3f, %.0f%% white, change %.4f' % (
            t.name, a.shape[1], a.shape[0], peak, std, blown * 100, change)
        if peak > 0.02 and std > 0.005 and blown < 0.5 and change > 0.0005:
            good.append(desc)
        else:
            notes.append('not counted: ' + desc)
    if good:
        notes.append('renders: ' + '; '.join(good))
    else:
        notes.append('no output TOP shows a moving, unsaturated image')

    errs = (root.errors(recurse=True) + root.scriptErrors(recurse=True)).strip()
    if errs:
        notes.append('errors: ' + errs[:200])
    warns = root.warnings(recurse=True).strip()
    if warns:
        notes.append('warnings: ' + warns[:120])
    return {'passed': bool(feedback) and bool(good) and not errs, 'notes': notes}
