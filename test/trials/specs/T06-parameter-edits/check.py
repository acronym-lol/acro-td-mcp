"""Pass: all five edits landed with the right parameter mode and value."""


def check(root, store):
    n, lv, t = root.op('noise1'), root.op('level1'), root.op('timer1')
    if None in (n, lv, t):
        return {'passed': False, 'notes': ['noise1, level1 or timer1 is gone']}
    results = {}

    tz = n.par.tz
    rates = (absTime.seconds * 0.5, root.time.seconds * 0.5, project.cookRate and absTime.frame / project.cookRate * 0.5)
    results['1 tz follows time'] = tz.mode == ParMode.EXPRESSION and any(abs(tz.eval() - r) < 0.1 for r in rates)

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
