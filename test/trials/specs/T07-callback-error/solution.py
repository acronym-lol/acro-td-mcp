"""Reference fix, used only by `run.ts --validate` to prove check.py can pass."""


def solve(root):
    x = root.op('on_scores')
    x.text = x.text.replace('for row in dat.rows():', 'for row in dat.rows()[1:]:')
    root.clearScriptErrors(recurse=True)
    return {}
