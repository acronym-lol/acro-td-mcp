"""Pass: the same operators and wires, nothing overlapping, every wire running left
to right, and the docked DATs still docked and next to their host.

Annotations an agent adds to group nodes don't change what the network does, and they
overlap the nodes they frame on purpose, so they're left out of both checks."""


def _ops(root):
    return [o for o in root.children if o.OPType != 'annotateCOMP']


def _wires(root):
    out = set()
    for o in root.children:
        for i, c in enumerate(o.inputConnectors):
            for s in c.connections:
                out.add((s.owner.name, o.name, i))
    return out


def check(root, store):
    notes = []
    names = sorted(o.name for o in _ops(root))
    if names != store['names']:
        notes.append('operators changed: %s' % sorted(set(names) ^ set(store['names'])))
    wires = _wires(root)
    expected = set(tuple(w) for w in store['wires'])
    if wires != expected:
        notes.append('wiring changed: missing %s, added %s' % (sorted(expected - wires), sorted(wires - expected)))
    for dat, host in store['docks'].items():
        d = root.op(dat)
        if d is None or d.dock is None or d.dock.name != host:
            notes.append('%s is no longer docked to %s' % (dat, host))
            continue
        h = d.dock
        dist = ((d.nodeCenterX - h.nodeCenterX) ** 2 + (d.nodeCenterY - h.nodeCenterY) ** 2) ** 0.5
        if dist > 400:
            notes.append('%s is %d units from %s' % (dat, dist, host))
    free = [k for k in _ops(root) if k.dock is None]
    overlaps = sum(1 for i, a in enumerate(free) for b in free[i + 1:]
                   if a.nodeX < b.nodeX + b.nodeWidth and b.nodeX < a.nodeX + a.nodeWidth
                   and a.nodeY < b.nodeY + b.nodeHeight and b.nodeY < a.nodeY + a.nodeHeight)
    if overlaps:
        notes.append('%d overlapping pairs' % overlaps)
    backward = [(s, d) for s, d, _ in wires if root.op(s) and root.op(d) and root.op(s).nodeX >= root.op(d).nodeX]
    if backward:
        notes.append('wires running right to left: %s' % backward)
    passed = not notes
    if passed:
        notes.append('tidy, same wiring, docks attached')
    return {'passed': passed, 'notes': notes}
