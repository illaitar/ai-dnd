"""Pure math for character levels, D&D 5e-paced skill picks, and infinite skill rank growth.

Core rule:
- Every skill grants a distinct mechanic (active maneuver, reactive trigger, or world rule).
- Percentage / numeric scaling comes strictly from the skill's own infinite rank (1..∞),
  grown by actually using the skill in play AND by narrative/tactical insights.
"""

from __future__ import annotations

import math


def xp_for_level(level: int) -> int:
    """XP required to advance from `level` to `level + 1` (level >= 1)."""
    lv = max(1, int(level))
    return round(100 * (lv**1.45))


def level_from_xp(total_xp: int) -> tuple[int, int, int]:
    """Convert cumulative XP into (level, xp_into_level, xp_needed_for_next)."""
    rem = max(0, int(total_xp))
    lvl = 1
    while True:
        need = xp_for_level(lvl)
        if rem < need:
            return lvl, rem, need
        rem -= need
        lvl += 1


def skill_xp_needed(rank: int) -> int:
    """Usage XP required to advance a skill from `rank` to `rank + 1` (unbounded)."""
    r = max(1, int(rank))
    return round(25 * (r**1.35))


def rank_pct(rank: int) -> int:
    """Infinite percentage scaling bonus from skill rank (0% at rank 1, unbounded upward).

    Ranks 1..10 scale linearly (+12% per rank, up to +108%).
    Ranks 11..∞ keep growing forever via smooth logarithmic continuation so rank 50 > rank 25
    without breaking bounded D&D d20 math.
    """
    r = max(1, int(rank))
    if r <= 10:
        return (r - 1) * 12
    return 108 + round(16 * math.log2(r - 8))


def rank_mult(rank: int) -> float:
    """Multiplicative scale factor (1.0 at rank 1, grows infinitely with rank)."""
    return round(1.0 + rank_pct(rank) / 100.0, 3)


def rank_bonus(rank: int, step: int = 3) -> int:
    """Integer bonus (+1 every `step` ranks, unbounded for infinite skill progression)."""
    r = max(1, int(rank))
    return (r - 1) // max(1, int(step))


def apply_skill_xp(entry: dict, delta_xp: int) -> tuple[int, int]:
    """Add usage XP to a skill state dict in-place; returns (old_rank, new_rank)."""
    old_rank = max(1, int(entry.get("rank", 1)))
    rank = old_rank
    xp = max(0, int(entry.get("use_xp", 0))) + max(0, int(delta_xp))
    entry["uses"] = int(entry.get("uses", 0)) + 1
    while xp >= skill_xp_needed(rank):
        xp -= skill_xp_needed(rank)
        rank += 1
    entry["rank"] = rank
    entry["use_xp"] = xp
    return old_rank, rank


def apply_skill_insight(entry: dict, text: str, gt: int, *, full_rank: bool = True) -> tuple[int, int]:
    """Grant an insight (озарение) on a skill: jumps +1 full rank (or +60% threshold) + logs memory."""
    old_rank = max(1, int(entry.get("rank", 1)))
    if full_rank:
        entry["rank"] = old_rank + 1
        new_rank = old_rank + 1
    else:
        boost = max(10, round(skill_xp_needed(old_rank) * 0.6))
        old_rank, new_rank = apply_skill_xp(entry, boost)
    insights = entry.setdefault("insights", [])
    insights.append({"text": str(text).strip()[:160], "gt": int(gt), "rank": new_rank})
    if len(insights) > 20:
        del insights[:-20]
    return old_rank, new_rank
