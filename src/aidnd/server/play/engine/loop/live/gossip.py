"""NPC↔NPC gossip transfer during live-scene speech: strips recursive telephone prefixes,
deduplicates on the core fact, and nudges listener caution on severe crimes.

Key functions
-------------
_gossip(actor_st, actor_name, target_st) -> None : Transfer one salient rumor from speaker to listener.
"""

from __future__ import annotations

import re

from aidnd.server.play.engine.core import PLAYER, _mt

_GOSSIP_PREFIX_RE = re.compile(r"^(?:[^:]{1,40}\s+рассказал\(а\)\s+мне:\s*)+")
_SEVERE_GOSSIP_RE = re.compile(r"(убил|зарезал|обокрал|ограбил|угрожал|душегуб)", re.IGNORECASE)


def _gossip(actor_st, actor_name: str, target_st) -> None:
    """NPC↔NPC talk carries vivid memory — gossip spreads without telephone-prefix recursion,
    dedupes on the core fact, and gently shifts listener caution on severe crimes."""
    juicy = [
        m
        for m in actor_st.memory.items
        if m.importance >= 0.4 and (PLAYER in (m.about or []) or m.importance >= 0.6)
    ]
    if not juicy:
        return
    m = juicy[-1]
    core_txt = _GOSSIP_PREFIX_RE.sub("", m.text).strip()
    if not core_txt:
        return
    if any(_GOSSIP_PREFIX_RE.sub("", x.text).strip() == core_txt for x in target_st.memory.items[-60:]):
        return
    tale = f"{actor_name} рассказал(а) мне: {core_txt}"
    target_st.memory.add(tale, _mt(), max(0.25, m.importance - 0.15), kind="gossip", about=m.about)
    if _SEVERE_GOSSIP_RE.search(core_txt):
        for subj in (m.about or ()):
            if subj and subj != target_st.config.id:
                r = target_st.rel(subj)
                r["fear"] = min(1.0, r.get("fear", 0.0) + 0.10)
                r["affinity"] = max(-1.0, r.get("affinity", 0.0) - 0.08)
