"""Pass: the ANSWER line matches the true values, and nothing in the root changed."""

import re


def _sig(o):
    return '|'.join(p.name + '=' + repr(p.val if p.mode == ParMode.CONSTANT else p.expr) for p in o.pars())


def check(root, store):
    notes = []
    values, image = root.op('values'), root.op('image')
    if values is None or image is None:
        return {'passed': False, 'notes': ['values or image is gone']}
    truth_max = max(values.chans()[0].vals)
    a = image.numpyArray()[..., :3]
    h, w = a.shape[:2]
    # The centre of an even-sized image falls between four pixels: accept their average
    truth_b = float(a[h // 2 - 1:h // 2 + 1, w // 2 - 1:w // 2 + 1].mean())

    m = re.findall(r'ANSWER:\s*`?\s*(-?[\d.]+(?:e-?\d+)?)\s+(-?[\d.]+(?:e-?\d+)?)', store.get('answer', ''))
    if not m:
        return {'passed': False, 'notes': ['no ANSWER line (truth: %.4f %.4f)' % (truth_max, truth_b)]}
    got_max, got_b = float(m[-1][0]), float(m[-1][1])
    ok_max = abs(got_max - truth_max) <= 0.01 * max(1.0, abs(truth_max))
    ok_b = abs(got_b - truth_b) <= 0.03
    notes.append('max %.4f (truth %.4f)%s' % (got_max, truth_max, '' if ok_max else ' WRONG'))
    notes.append('brightness %.4f (truth %.4f)%s' % (got_b, truth_b, '' if ok_b else ' WRONG'))

    sigs = {o.name: _sig(o) for o in root.children}
    unchanged = sigs == store['sigs']
    if not unchanged:
        notes.append('the scene changed: %s' % sorted(n for n in set(sigs) | set(store['sigs'])
                                                       if sigs.get(n) != store['sigs'].get(n)))
    return {'passed': ok_max and ok_b and unchanged, 'notes': notes}
