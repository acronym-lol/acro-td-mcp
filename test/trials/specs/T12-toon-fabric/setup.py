"""Nothing to build: the agent filters T09's fabric, which must already be in the scene.

Records T09's operators so the check can tell whether the simulation was left alone.
"""

SIM = '/trials/T09_fabric_pops'


def setup(root):
    sim = op(SIM)
    if sim is None or sim.op('out1') is None:
        raise RuntimeError('T12 filters T09: run T09 first (no %s/out1)' % SIM)
    return {'sim': sorted('%s:%s' % (o.path, o.OPType) for o in sim.findChildren())}
