"""Nothing to build: the agent filters T10's fluid, which must already be in the scene.

Records T10's operators so the check can tell whether the simulation was left alone.
"""

SIM = '/trials/T10_fluid_tops'


def setup(root):
    sim = op(SIM)
    if sim is None or sim.op('out') is None:
        raise RuntimeError('T11 filters T10: run T10 first (no %s/out)' % SIM)
    return {'sim': sorted('%s:%s' % (o.path, o.OPType) for o in sim.findChildren())}
