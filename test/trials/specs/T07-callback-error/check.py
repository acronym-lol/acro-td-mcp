"""Pass: after a fresh change to the table, `total` holds the right sum and no
script errors appear."""


def _sum(table):
    total = 0
    for row in table.rows()[1:]:
        try:
            total += int(float(row[1].val))
        except (ValueError, IndexError):
            pass
    return total


def sample(root, store):
    root.clearScriptErrors(recurse=True)
    s = root.op('scores')
    if s is not None:
        s.appendRow(['eve', 11])
    return {}


def check(root, store):
    s, t = root.op('scores'), root.op('total')
    if s is None or t is None:
        return {'passed': False, 'notes': ['scores or total is gone']}
    want = str(_sum(s))
    got = t.text.strip()
    errs = root.scriptErrors(recurse=True).strip()
    notes = ['total %r, expected %r' % (got, want)]
    if errs:
        notes.append('script errors: ' + errs[:200])
    return {'passed': got == want and not errs, 'notes': notes}
