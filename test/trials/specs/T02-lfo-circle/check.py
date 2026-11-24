"""Pass: LFO -> Analyze (maximum) drives a Circle TOP's radius, which changes over
time; no errors; nothing overlaps in the network."""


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


def _upstream_has(o, kind):
    seen, todo = set(), [o]
    while todo:
        cur = todo.pop()
        for i in cur.inputs:
            if i.path in seen:
                continue
            seen.add(i.path)
            if i.type == kind:
                return True
            todo.append(i)
    return False


def _driven(par, analyze):
    """The parameter reads the Analyze CHOP or something downstream of it."""
    sources = {analyze.path} | _downstream(analyze)
    if par.mode == ParMode.EXPRESSION:
        return any(op(p).name in par.expr for p in sources)
    if par.mode == ParMode.EXPORT:
        return par.exportOP is not None and par.exportOP.path in sources
    return False


def _radii(root):
    return {c.path: [c.par.radiusx.eval(), c.par.radiusy.eval()] for c in root.findChildren(type=circleTOP)}


def sample(root, store):
    return {'radii': _radii(root)}


def check(root, store):
    notes = []
    circles = root.findChildren(type=circleTOP)
    analyzes = [a for a in root.findChildren(type=analyzeCHOP) if _upstream_has(a, 'lfo')]
    if not circles or not analyzes:
        return {'passed': False, 'notes': ['need a Circle TOP and an Analyze CHOP fed by an LFO; found %d and %d'
                                           % (len(circles), len(analyzes))]}
    driven = [c for c in circles if any(_driven(p, a) for p in (c.par.radiusx, c.par.radiusy) for a in analyzes)]
    if not driven:
        notes.append("no circle's radius reads the Analyze CHOP")
    maxed = [a for a in analyzes if a.par.function.eval() == 'maximum']
    if not maxed:
        notes.append('the Analyze CHOP is set to %s, not maximum' % analyzes[0].par.function.eval())
    before = store.get('radii', {})
    after = _radii(root)
    moving = any(before.get(p) and before[p] != r for p, r in after.items())
    if not moving:
        notes.append("the radius didn't change over 15 frames")
    errs = (root.errors(recurse=True) + root.scriptErrors(recurse=True)).strip()
    if errs:
        notes.append('errors: ' + errs[:200])
    # Annotations overlap what they frame on purpose (Envoy's Embot mascot is drawn from them by default)
    kids = [k for k in root.children if k.dock is None and k.OPType != 'annotateCOMP']
    overlaps = sum(1 for i, a in enumerate(kids) for b in kids[i + 1:]
                   if a.nodeX < b.nodeX + b.nodeWidth and b.nodeX < a.nodeX + a.nodeWidth
                   and a.nodeY < b.nodeY + b.nodeHeight and b.nodeY < a.nodeY + a.nodeHeight)
    if overlaps:
        notes.append('%d overlapping nodes' % overlaps)
    passed = bool(driven) and bool(maxed) and moving and not errs and not overlaps
    if passed:
        notes.append('radius driven by ' + ', '.join(a.name for a in analyzes))
    return {'passed': passed, 'notes': notes}
