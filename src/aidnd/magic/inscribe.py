"""Inscribe: LLM "manifests" pure circle into world LAW (role A) and plays out WILD MAGIC (role B).

Role A — law-scribe: receives circle DRAWING (glyphs × size × position × rings) and geometry rules;
outputs law ENTIRELY — essence (kind, free-form!), power, target, mechanics. Freeform: flight,
illusion, mist, light — anything that honestly follows from the drawing. Server CLAMPS law to power
budget (power_budget) — LLM free in essence, not in power. Cache in world-grimoire by drawing hash.
Role B — broken circle: outcome from LIMITED menu (cannot break world).

LLMInscriber — sole runtime path (roles spell_scribe/wild_magic); StubInscriber — TESTS ONLY.

Key functions
-------------
clamp_law(d: dict, comp) -> dict : clamps spell law to power budget; validates all fields.
Inscriber : base class for spell inscription (role A) and wild magic outcome (role B).
LLMInscriber : LLM-powered inscriber; spell_scribe role writes laws, wild_magic role handles chaos.
"""

from __future__ import annotations

from ..inference import (
    LLMBadOutput,
    parse_json_object,
    validate_spell_law,
    validate_wild_magic,
)
from .grammar import RULES_RU, anchor, base_law, describe, load, power_budget

# wild magic outcomes — mechanically safe menu (magical chaos bounded by this list) --------
WILD_EFFECTS = ("backfire", "nothing", "scorch", "warp", "boon")

# free law kinds — hint to law-scribe (list is open: kind can be another word)
LAW_KINDS = ("damage", "heal", "status", "ward", "light", "reveal", "unlock", "illusion",
             "movement", "environment", "communication", "conjure", "other")


def _parse_json(text: str | None) -> dict | None:
    return parse_json_object(text)


_SCRIBE_SYS = (
    "Ты — ЗАКОНОПИСЕЦ магии тёмно-фэнтезийного фронтира (D&D в духе Witch Hat Atelier). Маг начертил "
    "ЧИСТЫЙ круг; тебе дан его РИСУНОК и правила геометрии. ПРОЯВИ круг в закон мира: что он ДЕЛАЕТ — "
    "выведи ЧЕСТНО из состава, размеров, положений и колец. Суть свободна (полёт, туман, свет, иллюзия, "
    "оковы — что следует из рисунка), но СИЛА строго в бюджете. Верни ТОЛЬКО JSON:\n"
    "name (звучное имя, рус., 1-3 слова); flavor (одна фраза — школа/суть); sensory (одна фраза — как "
    f"выглядит сотворение); kind (одно слово, напр. {', '.join(LAW_KINDS)}); power (целое 1..бюджет); "
    "target (self|touch|single|area|zone); range (клетки, 1..12); duration (раунды/минуты, 1..20); "
    "law (одна фраза: ЧТО делает круг — как закон, без «может»); taboo (true если закон тёмный/вредящий); "
    "mech — БОЕВАЯ механика, если применимо (иначе {}): {dice ('NdM', N≤power), dmg_type "
    "(fire|cold|poison|radiant|necrotic|bludgeoning), heal (целое ≤ 2×power), status {kind "
    "(bound|asleep|afraid), turns ≤ duration}, aoe {shape (burst|cloud|cone|wall), radius ≤ 1+power/3}, "
    "light|reveal|unlock (true)}. КОРОТКО, без прозы вне JSON. Магнитуды — ПРОПОРЦИОНАЛЬНЫ рисунку: "
    "крупный глиф — весомее, внутреннее кольцо — оттенок, обращение круга задаёт цель (на себя/вовне/вокруг)."
)

_WILD_SYS = (
    "Ты — ДИКАЯ МАГИЯ тёмно-фэнтезийного фронтира (D&D). Круг сорвался (противоречие в рисунке или "
    "свеча погасла на середине). Исход НЕПРЕДСКАЗУЕМ, но должен уложиться в меню. Верни ТОЛЬКО JSON: "
    "effect (строго одно из: backfire — отдача калечит мага; nothing — круг гаснет впустую; scorch — "
    "выброс стихии по округе; warp — искажает мага/место странным образом; boon — нежданная удача); "
    "magnitude (целое 1-3, сила исхода); element (стихия выброса из: огонь|лёд|яд|свет|тьма|камень — "
    "или пустая строка); text (одна-две фразы на русском: ярко, зловеще-иронично, КАК это выглядит). "
    "БЕЗ пояснений вне JSON."
)


def clamp_law(d: dict, comp) -> dict:
    """LLM law → constrained to drawing budget (validated via inference.schemas)."""
    budget = max(1, round(power_budget(comp)))
    return validate_spell_law(d, base_law(comp), budget)


class Inscriber:
    def scribe_law(self, comp, cls: dict) -> dict | None:        # role A: drawing → law
        raise NotImplementedError

    def wild(self, comp, reason: str, in_combat: bool) -> dict | None:  # role B
        raise NotImplementedError


class StubInscriber(Inscriber):
    """TESTS ONLY (runtime never builds): law from base_law, default backfire."""

    def scribe_law(self, comp, cls: dict) -> dict:
        return base_law(comp)

    def wild(self, comp, reason: str, in_combat: bool) -> dict:
        n = 1 + (len(list(comp)) % 3)
        return {"effect": "backfire", "magnitude": n, "element": "",
                "text": f"Круг рвётся вразнос — {reason}. Отдача бьёт по чертящему."}


class LLMInscriber(Inscriber):
    """Real path: spell_scribe role manifests law, wild_magic role plays out chaos."""

    def __init__(self, manager):
        self.manager = manager

    def scribe_law(self, comp, cls: dict) -> dict:
        g = load()
        gloss = "; ".join(f"{e['ru']} — {e.get('flavor') or e.get('verb') or e.get('shape') or e.get('mod')}"
                          for e in g["all"].values())
        user = (f"{RULES_RU}\nСЛОВАРЬ ГЛИФОВ: {gloss}.\nРИСУНОК КРУГА: {describe(comp)}\n"
                f"Обращение: {anchor(comp)}. Проявь закон этого круга.")
        resp = self.manager.call("spell_scribe", [{"role": "system", "content": _SCRIBE_SYS},
                                                  {"role": "user", "content": user}],
                                 options={"temperature": 0.8})
        d = _parse_json(resp.get("content"))
        if not d or not d.get("name"):
            raise LLMBadOutput("spell_scribe: закон круга не разобран")
        return clamp_law(d, comp)

    def wild(self, comp, reason: str, in_combat: bool) -> dict:
        user = (f"Рисунок сорванного круга: {describe(comp)}. Причина срыва: {reason}. "
                f"{'Маг в бою.' if in_combat else 'Боя нет.'} Разыграй дикий исход.")
        resp = self.manager.call("wild_magic", [{"role": "system", "content": _WILD_SYS},
                                                {"role": "user", "content": user}],
                                 options={"temperature": 1.0})
        d = _parse_json(resp.get("content"))
        if not d:
            raise LLMBadOutput("wild_magic: дикий исход не разобран")
        return validate_wild_magic(d, load()["elements"], reason)
