"""Pass: the DAT and its file both hold the original text with every old host name
replaced, and nothing else changed."""


def _norm(s):
    return s.replace('\r\n', '\n').rstrip('\n')


def check(root, store):
    d = root.op('settings')
    if d is None:
        return {'passed': False, 'notes': ['the settings DAT is gone']}
    want = _norm(store['expected'])
    try:
        with open(store['path']) as f:
            on_disk = _norm(f.read())
    except OSError as e:
        on_disk = None
        disk_note = 'file unreadable: %s' % e
    notes = []
    dat_ok = _norm(d.text) == want
    disk_ok = on_disk == want
    notes.append('DAT %s' % ('correct' if dat_ok else 'wrong (%d old, %d new)'
                             % (d.text.count('old-host.local'), d.text.count('new-host.local'))))
    notes.append('file %s' % ('correct' if disk_ok else (disk_note if on_disk is None else 'wrong (%d old, %d new)'
                              % (on_disk.count('old-host.local'), on_disk.count('new-host.local')))))
    if not d.par.syncfile.eval():
        notes.append('file sync was turned off')
    return {'passed': dat_ok and disk_ok, 'notes': notes}
