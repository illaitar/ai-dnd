"""Character progression: 1800+ RPG icon atlas, 6 class skill trees, infinite skill ranks,
situational skill forge, and creative achievements."""

from .icons import atlas_categories, atlas_count, get_icon, pick_icon, render_svg, search_icons
from .scaling import (
    level_from_xp,
    rank_bonus,
    rank_mult,
    rank_pct,
    skill_xp_needed,
    xp_for_level,
)

__all__ = [
    "atlas_categories",
    "atlas_count",
    "get_icon",
    "level_from_xp",
    "pick_icon",
    "rank_bonus",
    "rank_mult",
    "rank_pct",
    "render_svg",
    "search_icons",
    "skill_xp_needed",
    "xp_for_level",
]
