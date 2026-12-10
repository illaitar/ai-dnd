"""Single pydantic validation and clamping boundary for LLM JSON outputs.

Every runtime LLM output (arbiter Intent/Plan, Verdict/Consequence, NPC brain NpcDecision,
magic SpellLaw/WildMagic, worldgen Persona, and quest ContractOffer) passes through here so
parsing, enum snapping, and numeric clamping live in one place.

Key functions
-------------
parse_json_object(text: str | None) -> dict | None : Strip fences and parse the outermost JSON dict.
validate_intent_plan(raw: dict, cap: int = 3) -> dict : Validate/clamp arbiter plan output.
validate_npc_decision(raw: dict, require_actions: bool = True) -> dict : Validate/clamp NPC mind output.
validate_spell_law(raw: dict, base: dict, budget: int) -> dict : Clamp LLM spell law to power budget.
validate_wild_magic(raw: dict, valid_elements, reason: str) -> dict : Clamp wild magic chaos outcome.
validate_persona(raw: dict, ctx_sex: str) -> dict : Validate/normalize NPC persona factsheet.
validate_contract_offer(raw: dict, default_reward: int = 5) -> dict : Validate/normalize contract offer.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

WILD_EFFECTS = ("backfire", "nothing", "scorch", "warp", "boon")
DMG_TYPES = ("fire", "cold", "poison", "radiant", "necrotic", "bludgeoning")
STATUS_KINDS = ("bound", "asleep", "afraid")
AOE_SHAPES = ("burst", "cloud", "cone", "wall")
CONTRACT_KINDS = ("bring", "deliver", "visit", "befriend", "dead")

PERSONA_SEX = ("m", "f")
PERSONA_AGE = ("young", "adult", "middle", "old")
PERSONA_BUILD = ("slight", "lean", "average", "broad", "heavy")
PERSONA_VOICE = ("clipped", "warm", "sharp", "flat", "hoarse", "soft", "booming")
PERSONA_STANCE = ("open", "guarded", "cold", "wary", "neutral")
PERSONA_ITEM_TIER = ("poor", "modest", "fine", "ornate")


def parse_json_object(text: str | None) -> dict | None:
    """Strip markdown code fences and parse the first/outermost JSON dict, or return None."""
    if not text:
        return None
    t = re.sub(r"```$", "", re.sub(r"^```(?:json)?", "", text.strip()).strip()).strip()
    for cand in (t, t[t.find("{") : t.rfind("}") + 1] if "{" in t and "}" in t else ""):
        if not cand:
            continue
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _enum(val: Any, allowed: tuple[str, ...], default: str) -> str:
    return val if val in allowed else default


def _str_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def _clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return max(lo, min(hi, default))


class IntentStepSchema(BaseModel):
    """Single action step emitted by the freeform arbiter."""

    model_config = ConfigDict(extra="allow")

    verb: str = "wait"
    manner: str | None = None
    npc: str | None = None
    item: str | None = None
    container: str | None = None
    zone: str | None = None
    place: str | None = None
    coins: int | None = None
    deal: dict[str, Any] | None = None
    detail: str | None = None


class IntentPlanSchema(BaseModel):
    """Validated arbiter response: verdict + capped step list + optional creative-feat flag."""

    verdict: str = "do"
    plan: list[dict[str, Any]] = Field(default_factory=list)
    creative: bool = False


def validate_intent_plan(raw: dict[str, Any], cap: int = 3) -> dict[str, Any]:
    """Normalize and clamp raw arbiter output into `{verdict, plan, creative}`."""
    if not isinstance(raw, dict):
        return IntentPlanSchema(verdict="do", plan=[{"verb": "wait", "detail": ""}]).model_dump()
    steps = raw.get("plan") if isinstance(raw.get("plan"), list) else [raw]
    steps = [dict(s) for s in steps if isinstance(s, dict)]
    verdict = str(raw.get("verdict") or "do")
    if verdict == "narrate":
        detail = next((s.get("detail") for s in steps if s.get("detail")), raw.get("detail"))
        steps = [{"verb": "wait", "detail": detail or ""}]
    if len(steps) > 1:
        steps = [s for s in steps if (s.get("verb") or "wait") != "wait"] or steps[:1]
    creative = bool(raw.get("creative"))
    return IntentPlanSchema(verdict=verdict, plan=steps[: max(1, cap)], creative=creative).model_dump()


class VerdictSchema(BaseModel):
    """Arbiter possibility/difficulty verdict for a contested freeform action."""

    possible: bool = True
    verdict: str = "do"
    difficulty: int = Field(default=12, ge=1, le=30)
    skill: str = ""
    reason: str = ""


class ConsequenceSchema(BaseModel):
    """Structured narrative consequence emitted after an action resolves."""

    narration: str = ""
    salient: str | None = None
    memory: str | None = None
    effects: list[dict[str, Any]] = Field(default_factory=list)


class NpcDecisionSchema(BaseModel):
    """Validated NPC brain output (think/does prose + capped tool sequence)."""

    think: str = ""
    does: str = ""
    actions: list[dict[str, Any]] = Field(default_factory=list)


def validate_npc_decision(raw: dict[str, Any], require_actions: bool = True) -> dict[str, Any]:
    """Validate and clamp an NPC brain decision dict; raises ValueError if actions are invalid."""
    if not isinstance(raw, dict):
        raise ValueError("npc decision must be a dict")
    raw_actions = raw.get("actions")
    if not isinstance(raw_actions, list) or (require_actions and not raw_actions):
        raise ValueError("npc decision missing actions")
    actions = [a for a in raw_actions if isinstance(a, dict)][:3]
    if require_actions and not actions:
        raise ValueError("npc decision has no dict actions")
    model = NpcDecisionSchema(
        think=str(raw.get("think") or "")[:160],
        does=str(raw.get("does") or "")[:160],
        actions=actions,
    )
    return model.model_dump()


class SpellLawSchema(BaseModel):
    """Clamped spell law produced by the magic inscriber."""

    model_config = ConfigDict(extra="allow")

    name: str
    flavor: str = ""
    sensory: str = ""
    law: str = ""
    kind: str = "other"
    target: str = "single"
    power: int = Field(ge=1)
    range: int = Field(default=1, ge=1, le=12)
    duration: int = Field(default=1, ge=1, le=20)
    taboo: bool = False
    mech: dict[str, Any] | None = None


def validate_spell_law(raw: dict[str, Any], base: dict[str, Any], budget: int) -> dict[str, Any]:
    """Clamp LLM spell law fields to the circle's power budget while preserving base grammar."""
    cap = max(1, int(budget))
    law = dict(base)
    law["name"] = str(raw.get("name") or law["name"])[:40]
    for k in ("flavor", "sensory", "law", "kind", "target"):
        if raw.get(k):
            law[k] = str(raw[k])[:160]
    law["taboo"] = bool(raw.get("taboo", law.get("taboo")))
    law["power"] = _clamp_int(raw.get("power", law["power"]), 1, cap, law["power"])
    law["range"] = _clamp_int(raw.get("range", law.get("range", 1)), 1, 12, law.get("range", 1))
    law["duration"] = _clamp_int(
        raw.get("duration", law.get("duration", 1)), 1, 20, law.get("duration", 1)
    )

    m = raw.get("mech") if isinstance(raw.get("mech"), dict) else {}
    mech: dict[str, Any] = {}
    dice = str(m.get("dice") or "")
    if re.fullmatch(r"\d{1,2}d\d{1,2}", dice):
        n, faces = dice.split("d")
        mech["damage"] = {
            "dice": f"{_clamp_int(n, 1, law['power'], 1)}d{_clamp_int(faces, 2, 8, 4)}",
            "type": _enum(m.get("dmg_type"), DMG_TYPES, "fire"),
        }
    if m.get("heal"):
        try:
            mech["heal"] = max(1, min(2 * law["power"], int(m["heal"])))
        except (TypeError, ValueError):
            pass
    st = m.get("status") if isinstance(m.get("status"), dict) else None
    if st and st.get("kind") in STATUS_KINDS:
        mech["status"] = {
            "kind": st["kind"],
            "turns": _clamp_int(st.get("turns", 1), 1, law["duration"], 1),
        }
    ao = m.get("aoe") if isinstance(m.get("aoe"), dict) else None
    if ao and ao.get("shape") in AOE_SHAPES:
        mech["aoe"] = {
            "shape": ao["shape"],
            "radius": _clamp_int(ao.get("radius", 1), 1, 1 + law["power"] // 3, 1),
        }
    for flag in ("light", "reveal", "unlock"):
        if m.get(flag):
            mech[flag] = True
    if mech or "mech" in raw:
        law["mech"] = mech
    SpellLawSchema.model_validate(law)
    return law


class WildMagicSchema(BaseModel):
    """Clamped wild-magic backfire outcome."""

    effect: str = "backfire"
    magnitude: int = Field(default=1, ge=1, le=3)
    element: str = ""
    text: str = ""


def validate_wild_magic(
    raw: dict[str, Any], valid_elements: Iterable[str], reason: str
) -> dict[str, Any]:
    """Validate and clamp a wild magic chaos outcome to the safe menu."""
    elems = set(valid_elements)
    eff = _enum(raw.get("effect"), WILD_EFFECTS, "backfire")
    elem = str(raw.get("element") or "")
    if elem not in elems:
        elem = ""
    mag = _clamp_int(raw.get("magnitude", 1), 1, 3, 1)
    text = str(raw.get("text") or "")[:200] or f"Круг идёт вразнос — {reason}."
    return WildMagicSchema(effect=eff, magnitude=mag, element=elem, text=text).model_dump()


class PersonaItemSchema(BaseModel):
    name: str
    tier: str = "modest"
    note: str = ""


class PersonaLookSchema(BaseModel):
    face: str = ""
    hair: str = ""
    skin: str = ""
    clothing: str = ""
    marks: list[str] = Field(default_factory=list)


class PersonaSecretSchema(BaseModel):
    what: str
    where: str = ""
    gate: str = ""


class PersonaGearSchema(BaseModel):
    weapon: PersonaItemSchema | None = None
    offhand: PersonaItemSchema | None = None
    armor: PersonaItemSchema | None = None
    garb: PersonaItemSchema | None = None
    trinkets: list[PersonaItemSchema] = Field(default_factory=list)


class PersonaCarrySchema(BaseModel):
    coins: int = Field(default=0, ge=0)
    goods: list[str] = Field(default_factory=list)
    personal: list[str] = Field(default_factory=list)


class PersonaSchema(BaseModel):
    """Normalized NPC persona factsheet emitted by character_writer."""

    sex: str = "m"
    age: str = "adult"
    build: str = "average"
    race: str = "человек"
    look: PersonaLookSchema = Field(default_factory=PersonaLookSchema)
    voice: str = "clipped"
    speech: list[str] = Field(default_factory=list)
    stance: str = "neutral"
    origin: str = ""
    background: list[str] = Field(default_factory=list)
    wants: list[str] = Field(default_factory=list)
    fears: list[str] = Field(default_factory=list)
    quirk: str = ""
    secret: PersonaSecretSchema | None = None
    ties: list[str] = Field(default_factory=list)
    rumors: list[str] = Field(default_factory=list)
    portrait: list[str] = Field(default_factory=list)
    gear: PersonaGearSchema = Field(default_factory=PersonaGearSchema)
    carry: PersonaCarrySchema = Field(default_factory=PersonaCarrySchema)
    valuables: list[str] = Field(default_factory=list)


def _persona_item(val: Any) -> PersonaItemSchema | None:
    if not isinstance(val, dict) or not str(val.get("name") or "").strip():
        return None
    return PersonaItemSchema(
        name=str(val["name"]).strip(),
        tier=_enum(val.get("tier"), PERSONA_ITEM_TIER, "modest"),
        note=str(val.get("note") or "").strip(),
    )


def validate_persona(raw: dict[str, Any] | None, ctx_sex: str) -> dict[str, Any]:
    """Validate and normalize an NPC persona dict against allowed enums and structure."""
    d = raw if isinstance(raw, dict) else {}
    look = d.get("look") if isinstance(d.get("look"), dict) else {}
    gear = d.get("gear") if isinstance(d.get("gear"), dict) else {}
    carry = d.get("carry") if isinstance(d.get("carry"), dict) else {}
    secret_raw = d.get("secret") if isinstance(d.get("secret"), dict) and d["secret"].get("what") else None
    try:
        coins = max(0, int(carry.get("coins", 0)))
    except (TypeError, ValueError):
        coins = 0
    portrait = [w for w in _str_list(d.get("portrait")) if re.search("[A-Za-z]", w)]
    model = PersonaSchema(
        sex=ctx_sex if ctx_sex in PERSONA_SEX else _enum(d.get("sex"), PERSONA_SEX, "m"),
        age=_enum(d.get("age"), PERSONA_AGE, "adult"),
        build=_enum(d.get("build"), PERSONA_BUILD, "average"),
        race=str(d.get("race") or "человек").strip(),
        look=PersonaLookSchema(
            face=str(look.get("face", "") or "").strip(),
            hair=str(look.get("hair", "") or "").strip(),
            skin=str(look.get("skin", "") or "").strip(),
            clothing=str(look.get("clothing", "") or "").strip(),
            marks=_str_list(look.get("marks")),
        ),
        voice=_enum(d.get("voice"), PERSONA_VOICE, "clipped"),
        speech=_str_list(d.get("speech")),
        stance=_enum(d.get("stance"), PERSONA_STANCE, "neutral"),
        origin=str(d.get("origin") or "").strip(),
        background=_str_list(d.get("background")),
        wants=_str_list(d.get("wants")),
        fears=_str_list(d.get("fears")),
        quirk=str(d.get("quirk") or "").strip(),
        secret=(
            PersonaSecretSchema(
                what=str(secret_raw.get("what", "")),
                where=str(secret_raw.get("where", "")),
                gate=str(secret_raw.get("gate", "")),
            )
            if secret_raw
            else None
        ),
        ties=_str_list(d.get("ties")),
        rumors=_str_list(d.get("rumors")),
        portrait=portrait,
        gear=PersonaGearSchema(
            weapon=_persona_item(gear.get("weapon")),
            offhand=_persona_item(gear.get("offhand")),
            armor=_persona_item(gear.get("armor")),
            garb=_persona_item(gear.get("garb")),
            trinkets=[it for it in (_persona_item(x) for x in (gear.get("trinkets") or [])) if it],
        ),
        carry=PersonaCarrySchema(
            coins=coins,
            goods=_str_list(carry.get("goods")),
            personal=_str_list(carry.get("personal")),
        ),
        valuables=_str_list(d.get("valuables")),
    )
    return model.model_dump()


class ContractStepSchema(BaseModel):
    """Single step spec emitted by the contract-generation LLM call."""

    kind: str = "bring"
    want: str = ""
    target: str = ""


class ContractOfferSchema(BaseModel):
    """Validated contract offer emitted by an NPC giver."""

    steps: list[ContractStepSchema] = Field(default_factory=list)
    reward: int = Field(default=5, ge=0)
    pitch: str = ""


def validate_contract_offer(raw: dict[str, Any], default_reward: int = 5) -> dict[str, Any]:
    """Validate and normalize raw contract JSON into `{steps, reward, pitch}`."""
    if not isinstance(raw, dict):
        return ContractOfferSchema(reward=max(0, default_reward)).model_dump()
    raw_steps = raw.get("steps") if isinstance(raw.get("steps"), list) and raw["steps"] else [raw]
    steps: list[ContractStepSchema] = []
    for sp in raw_steps[:3]:
        if not isinstance(sp, dict):
            continue
        steps.append(
            ContractStepSchema(
                kind=_enum(sp.get("kind"), CONTRACT_KINDS, "bring"),
                want=str(sp.get("want") or "").strip(),
                target=str(sp.get("target") or "").strip(),
            )
        )
    try:
        reward = max(0, int(raw.get("reward") or default_reward))
    except (TypeError, ValueError):
        reward = max(0, default_reward)
    pitch = str(raw.get("pitch") or "").strip()
    return ContractOfferSchema(steps=steps, reward=reward, pitch=pitch).model_dump()
