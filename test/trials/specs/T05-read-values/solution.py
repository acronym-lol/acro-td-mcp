"""Reference answer, used only by `run.ts --validate` to prove check.py can pass.
Reads without changing anything, and returns the text an agent would reply with."""


def solve(root):
    mx = max(root.op('values').chans()[0].vals)
    a = root.op('image').numpyArray()[..., :3]
    h, w = a.shape[:2]
    b = float(a[h // 2 - 1:h // 2 + 1, w // 2 - 1:w // 2 + 1].mean())
    return {'answer': 'Here you go.\nANSWER: %.5f %.5f' % (mx, b)}
