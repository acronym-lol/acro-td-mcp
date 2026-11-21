"""A scores table watched by a DAT Execute whose callback trips over the header row.
The error only shows in scriptErrors(), not errors()."""

CALLBACK = '''def onTableChange(dat, prevDAT, info):
    total = 0
    for row in dat.rows():
        total += int(row[1].val)
    op('total').text = str(total)
    return
'''


def setup(root):
    s = root.create(tableDAT, 'scores')
    s.clear()
    for row in (['name', 'score'], ['ann', 12], ['bo', 7], ['cy', 30]):
        s.appendRow(row)
    s.nodeX, s.nodeY = 0, 0
    t = root.create(textDAT, 'total')
    t.text = ''
    t.nodeX, t.nodeY = 400, 0
    x = root.create(datexecuteDAT, 'on_scores')
    x.text = CALLBACK
    x.par.dat = s
    x.par.tablechange = True
    x.nodeX, x.nodeY = 200, -150
    # Make the callback fail once, so the error is there to find
    run("op(%r).appendRow(['dee', 5])" % s.path, delayFrames=2)
    return None
