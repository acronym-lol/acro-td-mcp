"""Reference layout, used only by `run.ts --validate` to prove check.py can pass:
columns by depth along the wires, one row per chain, docked DATs under their host."""


def solve(root):
    free = [o for o in root.children if o.dock is None]
    depth = {}

    def d(o):
        if o.name not in depth:
            depth[o.name] = 1 + max([d(i) for i in o.inputs] or [-1])
        return depth[o.name]

    rows = {}
    for o in sorted(free, key=lambda o: (o.family, o.name)):
        col = d(o)
        row = rows.setdefault((o.family, col), 0)
        rows[(o.family, col)] += 1
        band = {'TOP': 0, 'CHOP': -600, 'DAT': -900}.get(o.family, -1200)
        o.nodeX, o.nodeY = col * 200, band - row * 150
    for o in root.children:
        if o.dock is not None:
            k = [x for x in o.dock.docked].index(o)
            o.nodeX, o.nodeY = o.dock.nodeX + k * 140, o.dock.nodeY - 200
    return {}
