"""Shared test setup: makes scripts/acromcp_core.py importable, plus small fakes."""

import os
import sys

SCRIPTS = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..', 'scripts'))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)


class FakeOp:
    """Just enough of a TouchDesigner operator for the layout helpers."""

    def __init__(self, name, x=0, y=0, w=130, h=90, docked=()):
        self.name = name
        self.path = '/test/' + name
        self.nodeX, self.nodeY = x, y
        self.nodeWidth, self.nodeHeight = w, h
        self.docked = list(docked)
