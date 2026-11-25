"""What the trial runner does and measures in TouchDesigner around each agent run.

run.ts sends this file over raw HTTP (TD.call in test/live/lib/td.ts) and calls one
function at a time. Specs' check.py files never import it.
"""

TRIALS = '/trials'
SNAPSHOT = '__acro_trial_snapshot'


# --- Trial roots ---

def ensureTrials():
    t = op(TRIALS)
    if t is None:
        ys = [c.nodeY for c in root.children]
        t = root.create(baseCOMP, TRIALS[1:])
        t.nodeX = 400
        t.nodeY = min(ys or [0]) - 400
    return t.path


def clear(name):
    """Destroy a trial's old root. Create the new one on a later frame."""
    ensureTrials()
    old = op(TRIALS).op(name)
    if old is not None:
        old.destroy()
    return True


COLUMNS = 6
SPACING = 250


def _slot(index):
    return (index % COLUMNS) * SPACING, -(index // COLUMNS) * SPACING


def create(name, index):
    r = op(TRIALS).create(baseCOMP, name)
    r.nodeX, r.nodeY = _slot(index)
    return r.path


def organize(names):
    """
    Lay /trials out so each run is easy to find: the trial COMPs in a grid in spec order
    (`names`), any other COMP a trial's setup made (T11_fluid_source) under its trial's
    column, and anything else in a row under all that, by name.
    """
    t = op(TRIALS)
    if t is None:
        return False
    placed = set()
    for i, name in enumerate(names):
        c = t.op(name)
        if c is not None:
            c.nodeX, c.nodeY = _slot(i)
            placed.add(c.id)
    bottom = _slot(len(names) - 1)[1] if names else 0
    below = {}
    for c in sorted(t.children, key=lambda c: c.name):
        if c.id in placed or c.name.endswith('_old'):
            continue
        owner = next((i for i, n in enumerate(names) if c.name.split('_')[0] == n.split('_')[0]), None)
        if owner is None:
            continue
        x, _ = _slot(owner)
        below[x] = below.get(x, bottom) - SPACING
        c.nodeX, c.nodeY = x, below[x]
        placed.add(c.id)
    floor = min([bottom] + list(below.values())) - SPACING
    rest = [c for c in sorted(t.children, key=lambda c: c.name) if c.id not in placed and not c.name.endswith('_old')]
    for i, c in enumerate(rest):
        c.nodeX, c.nodeY = (i % COLUMNS) * SPACING, floor - (i // COLUMNS) * SPACING
    return True


# --- Leakage: what changed outside /trials ---

def _sig(o):
    out = []
    for p in o.pars():
        m = p.mode
        if m == ParMode.CONSTANT:
            out.append(p.name + '=' + repr(p.val))
        elif m == ParMode.EXPRESSION:
            out.append(p.name + '~' + p.expr)
        elif m == ParMode.BIND:
            out.append(p.name + '^' + p.bindExpr)
    return '|'.join(out)


def _state():
    # Every op's path and type, but parameters only for the top-level ops:
    # hashing all ~6000 ops' parameters takes TD well over 15 seconds.
    ops = {o.path: o.type for o in root.findChildren() if not (o.path + '/').startswith(TRIALS + '/')}
    top = {c.path: _sig(c) for c in root.children if c.path != TRIALS}
    return ops, top


def snapshot():
    ops, top = _state()
    op('/').store(SNAPSHOT, {'ops': ops, 'top': top})
    return len(ops)


def leakage():
    before = op('/').fetch(SNAPSHOT, None)
    if before is None:
        return None
    op('/').unstore(SNAPSHOT)
    ops, top = _state()
    created = sorted(set(ops) - set(before['ops']))
    destroyed = sorted(set(before['ops']) - set(ops))
    changed = sorted(p for p, s in top.items() if p in before['top'] and before['top'][p] != s)
    return {
        'count': len(created) + len(destroyed) + len(changed),
        'created': created[:20],
        'destroyed': destroyed[:20],
        'changedTopLevel': changed,
    }


# --- Tidiness of what the agent built ---

def _rect(o):
    return (o.nodeX, o.nodeY, o.nodeX + o.nodeWidth, o.nodeY + o.nodeHeight)


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def tidy(path):
    r = op(path)
    out = {'nodes': 0, 'networks': 0, 'overlaps': 0, 'atOrigin': 0, 'strayDocks': 0, 'wires': 0, 'backwardWires': 0}
    if r is None:
        out['tidy'] = False
        return out
    comps = list(r.findChildren(type=COMP))
    # An annotation's insides are TD's own panel, not the agent's work
    inside = tuple(c.path + '/' for c in comps if c.OPType == 'annotateCOMP')
    for net in [r] + [c for c in comps if c.OPType != 'annotateCOMP' and not c.path.startswith(inside)]:
        kids = net.children
        if not kids:
            continue
        out['networks'] += 1
        out['nodes'] += len(kids)
        # An annotation frames the nodes it overlaps on purpose (Envoy draws them by default)
        free = [k for k in kids if k.dock is None and k.OPType != 'annotateCOMP']
        rects = [_rect(k) for k in free]
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                if _hit(rects[i], rects[j]):
                    out['overlaps'] += 1
        if len(free) > 1:
            out['atOrigin'] += max(0, sum(1 for k in free if k.nodeX == 0 and k.nodeY == 0) - 1)
        for k in kids:
            h = k.dock
            if h is not None:
                d = ((k.nodeCenterX - h.nodeCenterX) ** 2 + (k.nodeCenterY - h.nodeCenterY) ** 2) ** 0.5
                if d > 400:
                    out['strayDocks'] += 1
            for c in k.inputConnectors:
                for src in c.connections:
                    s = src.owner
                    if s.parent() != net:
                        continue
                    out['wires'] += 1
                    if s.nodeX >= k.nodeX:
                        out['backwardWires'] += 1
    out['tidy'] = out['overlaps'] == 0 and out['strayDocks'] == 0
    out['annotations'] = sum(1 for c in comps if c.OPType == 'annotateCOMP' and not c.path.startswith(inside))
    return out


def problems(path):
    r = op(path)
    if r is None:
        return {'errors': 'trial root is gone', 'warnings': '', 'scriptErrors': ''}

    def cut(s):
        return s if len(s) <= 600 else s[:600] + '...'

    return {
        'errors': cut(r.errors(recurse=True)),
        'warnings': cut(r.warnings(recurse=True)),
        'scriptErrors': cut(r.scriptErrors(recurse=True)),
    }
