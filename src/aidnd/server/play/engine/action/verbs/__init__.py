"""Per-verb action executors extracted from handlers/freeform.py.

Key functions
-------------
_ff() -> ModuleType : Compatibility facade hook for handlers.freeform monkeypatch seams.
"""

from __future__ import annotations


def _ff():
    """Return the handlers.freeform facade so legacy test monkeypatches stay effective."""
    from aidnd.server.play.handlers import freeform

    return freeform
