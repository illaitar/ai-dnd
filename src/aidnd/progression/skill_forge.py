"""Situational unique skill forge — births bespoke skills from memorable moments & creative play.

Two paths:
1. Seeded situational archetypes (triggered by rare combat/world feats: surviving at <=3 HP,
   winning a bloodless parley, warning a contract target, losing a companion, feint-kill).
2. LLM-forged creative skills (when the freeform arbiter flags a genuinely inventive solution):
   code bounds power & validates primitives via pydantic, LLM names the skill, writes its
   origin lore, chooses tags for the 1,800+ icon atlas, and picks a real combat/world primitive.
"""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

from .icons import pick_icon

# Validated mechanical primitives that every situational skill can execute for real in play
VALID_PRIMITIVES = (
    "stagger_strike",
    "sneak_attack",
    "cleave_aoe",
    "field_heal",
    "silver_parley",
    "smoke_bomb",
    "vicious_mockery",
    "fate_adv",
    "dirty_trick",
    "arcane_bolt",
    "party_rally",
    "riposte",
    "second_wind",
)

# Deterministic situational skills awarded by iconic gameplay moments
SITUATIONAL_BLUEPRINTS: dict[str, dict] = {
    "sit_last_stand": {
        "name": "Упрямство обречённого",
        "kind": "trigger",
        "target": "none",
        "per_combat": 1,
        "cost_mana": 0,
        "icon_kws": ("phoenix", "heart-beats", "skull"),
        "cat": "achievement",
        "desc": "Рождено на краю гибели: раз в бой при падении ниже 30% HP ты мгновенно восстанавливаешь 5 HP и получаешь преимущество на ответный удар (растёт с рангом).",
        "origin": "Выстоял в бою на последних каплях здоровья.",
        "effect": {"op": "second_wind", "hp_thresh": 0.30, "heal": 5, "grant_adv": True},
    },
    "sit_phantom_riposte": {
        "name": "Эхо финта",
        "kind": "active",
        "target": "foe",
        "per_combat": 1,
        "cost_mana": 0,
        "icon_kws": ("rapier", "fencing", "spark"),
        "cat": "combat",
        "desc": "Уникальный контрвыпад: бьёт с преимуществом и ошеломляет цель на 2 хода; по уже ошеломлённому наносит +1d6 урона (скейл от ранга).",
        "origin": "Открыто после смертельного удара из обманного финта.",
        "effect": {"op": "stagger_strike", "dice": "1d6", "stagger": 2},
    },
    "sit_silver_tongue": {
        "name": "Голос перемирия",
        "kind": "active",
        "target": "self",
        "per_combat": 1,
        "cost_mana": 0,
        "icon_kws": ("dove", "handshake", "crown"),
        "cat": "social",
        "desc": "Отточенный аргумент посреди звона клинков: переговоры (`parley`) в бою со снижением DC на 4 (растёт с рангом).",
        "origin": "Сумел остановить кровопролитие одним словом.",
        "effect": {"op": "silver_parley", "dc_cut": 4},
    },
    "sit_counterplot": {
        "name": "Удар в спину интриги",
        "kind": "active",
        "target": "foe",
        "per_combat": 1,
        "cost_mana": 0,
        "icon_kws": ("masks", "dagger", "chess"),
        "cat": "stealth",
        "desc": "Коварный приём двойного агента: сбивает разумного врага с толку (CHA vs WIS → `staggered` + урон, растёт с рангом).",
        "origin": "Переиграл заказчика, предупредив его жертву.",
        "effect": {"op": "vicious_mockery", "dice": "1d8"},
    },
    "sit_oath_of_ash": {
        "name": "Клятва пепла",
        "kind": "active",
        "target": "self",
        "per_combat": 1,
        "cost_mana": 0,
        "icon_kws": ("tombstone", "flame", "banner"),
        "cat": "combat",
        "desc": "Память о павшем соратнике: даёт тебе и отряду преимущество на следующий удар и снимает страх (сила растёт с рангом).",
        "origin": "Поклялся не сдаваться после гибели спутника.",
        "effect": {"op": "party_rally", "grant_adv": True, "heal": 3},
    },
}


class ForgedSkillSpec(BaseModel):
    """Strict pydantic boundary for LLM-forged situational skills (code owns balance)."""

    name: str = Field(..., min_length=3, max_length=40)
    desc: str = Field(..., min_length=12, max_length=220)
    origin: str = Field(..., min_length=8, max_length=140)
    primitive: Literal[
        "stagger_strike",
        "sneak_attack",
        "cleave_aoe",
        "field_heal",
        "silver_parley",
        "smoke_bomb",
        "vicious_mockery",
        "fate_adv",
        "dirty_trick",
        "arcane_bolt",
        "party_rally",
    ]
    icon_tags: list[str] = Field(default_factory=list, max_length=5)
    category: Literal["combat", "stealth", "ranged", "magic", "social", "craft", "defense", "achievement"] = "achievement"
    ach_title: str = Field(default="Творческий ход", min_length=3, max_length=42)
    ach_desc: str = Field(default="Решил задачу нестандартным способом.", min_length=8, max_length=160)


_PRIMITIVE_META: dict[str, dict] = {
    "stagger_strike": {"kind": "active", "target": "foe", "per_combat": 1, "cost_mana": 0, "effect": {"op": "stagger_strike", "dice": "1d6", "stagger": 2}},
    "sneak_attack": {"kind": "active", "target": "foe", "per_combat": 1, "cost_mana": 0, "effect": {"op": "sneak_attack", "dice": "2d6"}},
    "cleave_aoe": {"kind": "active", "target": "aoe", "per_combat": 1, "cost_mana": 0, "effect": {"op": "cleave_aoe", "dmg_mult": 0.9}},
    "field_heal": {"kind": "active", "target": "self", "per_combat": 1, "cost_mana": 0, "effect": {"op": "field_heal", "heal": 6}},
    "silver_parley": {"kind": "active", "target": "self", "per_combat": 1, "cost_mana": 0, "effect": {"op": "silver_parley", "dc_cut": 4}},
    "smoke_bomb": {"kind": "active", "target": "self", "per_combat": 1, "cost_mana": 0, "effect": {"op": "smoke_bomb", "radius": 1}},
    "vicious_mockery": {"kind": "active", "target": "foe", "per_combat": 1, "cost_mana": 0, "effect": {"op": "vicious_mockery", "dice": "1d8"}},
    "fate_adv": {"kind": "active", "target": "self", "per_combat": 1, "cost_mana": 0, "effect": {"op": "fate_adv"}},
    "dirty_trick": {"kind": "active", "target": "foe", "per_combat": 1, "cost_mana": 0, "effect": {"op": "dirty_trick", "dice": "1d4", "stagger": 2}},
    "arcane_bolt": {"kind": "active", "target": "foe", "per_combat": 1, "cost_mana": 4, "effect": {"op": "arcane_bolt", "dice": "1d8", "range": 8}},
    "party_rally": {"kind": "active", "target": "self", "per_combat": 1, "cost_mana": 0, "effect": {"op": "party_rally", "grant_adv": True}},
}


def make_blueprint_skill(bp_id: str, *, used_icons: set[str] | None = None) -> dict | None:
    bp = SITUATIONAL_BLUEPRINTS.get(bp_id)
    if not bp:
        return None
    icon = pick_icon(bp["icon_kws"], category=bp["cat"], exclude=used_icons)
    return {
        "id": bp_id,
        "name": bp["name"],
        "kind": bp["kind"],
        "target": bp["target"],
        "per_combat": bp["per_combat"],
        "cost_mana": bp["cost_mana"],
        "desc": bp["desc"],
        "origin": bp["origin"],
        "icon": icon,
        "effect": dict(bp["effect"]),
        "rank": 1,
        "use_xp": 0,
        "uses": 0,
        "insights": [],
        "situational": True,
    }


def forge_creative_skill_from_spec(spec: ForgedSkillSpec, seed: str, *, used_icons: set[str] | None = None) -> tuple[dict, dict]:
    """Turn a validated ForgedSkillSpec into a real playable skill dict + creative achievement dict."""
    meta = _PRIMITIVE_META[spec.primitive]
    sid = "sit:" + hashlib.md5(f"{seed}|{spec.name}".encode()).hexdigest()[:8]
    icon = pick_icon(spec.icon_tags or [spec.primitive], category=spec.category, exclude=used_icons)
    skill = {
        "id": sid,
        "name": spec.name.strip(),
        "kind": meta["kind"],
        "target": meta["target"],
        "per_combat": meta["per_combat"],
        "cost_mana": meta["cost_mana"],
        "desc": spec.desc.strip(),
        "origin": spec.origin.strip(),
        "icon": icon,
        "effect": dict(meta["effect"]),
        "rank": 1,
        "use_xp": 0,
        "uses": 0,
        "insights": [],
        "situational": True,
    }
    ach_icon = pick_icon([*(spec.icon_tags or []), "trophy", "star"], category="achievement", exclude=(used_icons or set()) | {icon})
    ach = {
        "id": "ach:c:" + sid.split(":", 1)[1],
        "title": spec.ach_title.strip(),
        "desc": spec.ach_desc.strip(),
        "icon": ach_icon,
        "creative": True,
        "reward_text": f"Уникальное умение «{skill['name']}»",
    }
    return skill, ach


def forge_creative_skill_llm(situation: str, action_text: str, model_mgr, *, used_icons: set[str] | None = None) -> tuple[dict, dict] | None:
    """Ask the LLM (through strict pydantic schema) to forge a situational skill from a creative feat."""
    if model_mgr is None:
        return None
    from aidnd.inference.schemas import parse_json_object

    sys_prompt = (
        "Ты мастер настольной D&D-игры. Игрок только что совершил яркий, нестандартный поступок. "
        "Придумай ему УНИКАЛЬНОЕ ситуативное умение, рождённое из этой ситуации, и творческое достижение.\n"
        "Верни СТРОГО JSON с полями: name (рус, 2-4 слова), desc (рус, 1-2 фразы о механике и духе), "
        "origin (рус, коротко откуда пришло умение), primitive (одно из: "
        + ", ".join(_PRIMITIVE_META.keys())
        + "), icon_tags (2-4 английских слова для подбора иконки, например ['fire','bottle','spark']), "
        "category (combat|stealth|ranged|magic|social|craft|defense|achievement), "
        "ach_title (рус название достижения), ach_desc (рус описание подвига)."
    )
    user_prompt = f"Ситуация: {situation}\nПоступок игрока: {action_text}"
    try:
        resp = model_mgr.call(
            "narrator",
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            options={"temperature": 0.6},
        )
        obj = parse_json_object((resp or {}).get("content"))
        if not obj:
            return None
        spec = ForgedSkillSpec.model_validate(obj)
        return forge_creative_skill_from_spec(spec, f"{situation}|{action_text}", used_icons=used_icons)
    except Exception:  # noqa: BLE001
        return None
