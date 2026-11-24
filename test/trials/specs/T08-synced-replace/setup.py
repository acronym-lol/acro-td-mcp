"""A text DAT synced to a file inside the project folder, with the old host name in four places.

The file lives in this module's gitignored test/trials/results/files/. Until 2026-11-23 it was in the
temp folder, outside the project, which TDMCP refuses to edit by design: a real project's synced files
normally sit inside it."""

import os

CONTENT = '''# Show control settings
PRIMARY = 'old-host.local'
BACKUP = 'old-host.local:9000'
OSC_TARGETS = ['old-host.local', 'stage-left.local']
# old-host.local is the rack PC; keep it in step with the patch sheet
TIMEOUT = 5
'''


def setup(root):
    folder = os.path.join(os.environ['ACRO_TD_MCP'], 'test', 'trials', 'results', 'files', 'T08')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'settings.py').replace('\\', '/')
    with open(path, 'w', newline='\n') as f:
        f.write(CONTENT)
    d = root.create(textDAT, 'settings')
    d.par.file = path
    d.par.syncfile = True
    d.nodeX, d.nodeY = 0, 0
    return {'path': path, 'expected': CONTENT.replace('old-host.local', 'new-host.local')}
