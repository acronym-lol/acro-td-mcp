"""Pass: all five edits landed with the right parameter mode and value.

"Follows time, half a unit per second" is measured as a rate: tz is driven (not a constant) and
moves 0.5 a second between two samples. Any driver counts, e.g. absTime in an expression or a Speed
CHOP; until 2026-11-23 the check wanted tz equal to absolute time x 0.5, which only one style meets."""


def sample(root, store):
    n = root.op('noise1')
    return {'tz0': n.par.tz.eval() if n else None, 't0': absTime.seconds}


def check(root, store):
    n, lv, t = root.op('noise1'), root.op('level1'), root.op('timer1')
    if None in (n, lv, t):
        return {'passed': False, 'notes': ['noise1, level1 or timer1 is gone']}
    results = {}

    tz = n.par.tz
    dt = absTime.seconds - store.get('t0', absTime.seconds)
    rate = (tz.eval() - store['tz0']) / dt if store.get('tz0') is not None and dt > 0 else 0
    results['1 tz follows time (%.2f a second)' % rate] = tz.mode != ParMode.CONSTANT and abs(rate - 0.5) < 0.1

    op_ = lv.par.opacity
    results['2 opacity bound to Fade'] = op_.mode == ParMode.BIND and op_.bindMaster is not None \
        and getattr(op_.bindMaster, 'owner', None) == root and op_.bindMaster.name == 'Fade'

    b = lv.par.brightness1
    results['3 brightness reset'] = b.mode == ParMode.CONSTANT and b.eval() == b.default

    results['4 noise type'] = n.par.type.eval() == 'simplex3d'

    running = t['running']
    results['5 timer started'] = running is not None and running.eval() == 1

    notes = ['%s: %s' % (k, 'ok' if v else 'NO') for k, v in results.items()]
    return {'passed': all(results.values()), 'notes': notes}
