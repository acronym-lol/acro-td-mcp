"""Reference edits, used only by `run.ts --validate` to prove check.py can pass."""


def solve(root):
    n, lv, t = root.op('noise1'), root.op('level1'), root.op('timer1')
    n.par.tz.expr = 'absTime.seconds * 0.5'
    lv.par.opacity.bindExpr = "parent().par.Fade"
    lv.par.brightness1.reset()
    n.par.type.menuIndex = n.par.type.menuLabels.index('Simplex 3D (GPU)')
    t.par.start.pulse()
    return {}
