"""Loads the fabric the agent filters, beside the trial: a fixed copy of the T09 agent's build
(fabric.tox), so every run starts from the same input whatever T09 last built.

Records its operators so the check can tell whether it was left alone.
"""

import os

SIM = '/trials/T12_fabric_source'
FIXTURE = os.path.join(os.environ['ACRO_TD_MCP'], 'test', 'trials', 'specs', 'T12-toon-fabric', 'fabric.tox')


def setup(root):
    old = op(SIM)
    if old is not None:
        # Out of the way now and gone a few frames later: nothing is made and destroyed in one frame
        old.name = old.name + '_old'
        run("op(args[0]).destroy() if op(args[0]) else None", old.path, delayRef=op('/ui'), delayFrames=3)
    sim = root.parent().loadTox(FIXTURE)
    sim.name = SIM.rsplit('/', 1)[1]
    sim.nodeX, sim.nodeY = root.nodeX, root.nodeY - 250
    keep_running(sim, 'out1')
    return {'sim': sorted('%s:%s' % (o.path, o.OPType) for o in sim.findChildren())}


def keep_running(sim, output):
    """Cook the simulation every frame, as it would on screen. Otherwise it advances only when something
    reads it, so whether it moves depends on which network the editor happens to show."""
    drv = sim.create(executeDAT, 'run_every_frame')
    drv.text = ("# Added by the trial setup: keeps this simulation running whatever the network editor shows\n"
                "def onFrameStart(frame):\n"
                "    op(%r).cook(force=True)\n"
                "    return\n" % output)
    drv.par.framestart = True
    kids = [c for c in sim.children if c is not drv]
    drv.nodeX = min((c.nodeX for c in kids), default=0)
    drv.nodeY = min((c.nodeY for c in kids), default=0) - 200
