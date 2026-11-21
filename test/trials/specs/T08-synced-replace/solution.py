"""Reference edit, used only by `run.ts --validate` to prove check.py can pass.
With file sync on, setting the DAT's text writes the file too."""


def solve(root):
    d = root.op('settings')
    d.text = d.text.replace('old-host.local', 'new-host.local')
    return {}
