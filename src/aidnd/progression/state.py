"""Persistent character progression state, D&D 5e-paced skill picks, infinite mastery,
situational skills, and achievement unlocking."""

from __future__ import annotations

import json
from typing import Any

from aidnd.server.play.engine.core import (
    _S,
    PB,
    _gt,
    _pc_hp,
    _pc_remember,
    _store,
    _wid,
)
from aidnd.server.play.mechanics.context import MechanicsContext, resolve_ctx

from .achievements import ACHIEVEMENT_BY_ID, ALL_ACHIEVEMENTS
from .scaling import (
    apply_skill_insight,
    apply_skill_xp,
    level_from_xp,
    rank_bonus,
    rank_mult,
    rank_pct,
    skill_xp_needed,
)
from .skill_forge import make_blueprint_skill
from .trees import ALL_SKILLS, CLASS_BY_ID, CLASSES, SKILL_BY_ID

_PROG_FLAG = "prog|pc"
_STATS = ("str", "dex", "con", "int", "wis", "cha")
_START_SKILL_POINTS = 3  # Origin + main arm + first fork choice right at level 1


def _ctx(ctx: MechanicsContext | None = None, *, session=None, store=None, pb=None):
    return resolve_ctx(
        ctx,
        session=session,
        store=store,
        pb=pb,
        default_session=_S,
        default_store_fn=_store,
        default_wid_fn=_wid,
        default_pb=PB,
    )


def _fresh_prog() -> dict[str, Any]:
    return {
        "xp": 0,
        "level": 1,
        "skill_points": _START_SKILL_POINTS,
        "stat_points": 0,
        "primary_class": None,
        "stat_bonus": {k: 0 for k in _STATS},
        "skills": {},         # {skill_id: {rank, use_xp, uses, insights}}
        "custom_skills": {},  # {sit_id: {...skill + rank/use_xp/uses/insights}}
        "achievements": {},   # {ach_id: {gt, title, desc, icon, reward_text, creative}}
        "counters": {},       # {event_name: count}
        "toasts": [],         # unread progression notifications for UI
    }


def load_prog(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict[str, Any]:
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    raw = st.flag_get(wid, _PROG_FLAG)
    if not raw:
        p = _fresh_prog()
        st.flag_set(wid, _PROG_FLAG, json.dumps(p, ensure_ascii=False))
        return p
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        data = _fresh_prog()
    base = _fresh_prog()
    base.update(data if isinstance(data, dict) else {})
    sb = {k: int((base.get("stat_bonus") or {}).get(k, 0)) for k in _STATS}
    base["stat_bonus"] = sb
    return base


def save_prog(
    prog: dict[str, Any],
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> None:
    _sess, st, _cfg_pb, wid = _ctx(ctx, session=session, store=store, pb=pb)
    st.flag_set(wid, _PROG_FLAG, json.dumps(prog, ensure_ascii=False))


def has_skill(prog: dict[str, Any], sid: str) -> bool:
    return sid in prog.get("skills", {}) or sid in prog.get("custom_skills", {})


def skill_rank(prog: dict[str, Any], sid: str) -> int:
    if sid in prog.get("skills", {}):
        return max(1, int(prog["skills"][sid].get("rank", 1)))
    if sid in prog.get("custom_skills", {}):
        return max(1, int(prog["custom_skills"][sid].get("rank", 1)))
    return 0


def skill_def_or_custom(prog: dict[str, Any], sid: str) -> dict | None:
    if sid in SKILL_BY_ID:
        s = SKILL_BY_ID[sid]
        return {
            "id": s.id,
            "cls": s.cls,
            "name": s.name,
            "kind": s.kind,
            "target": s.target,
            "per_combat": s.per_combat,
            "cost_mana": s.cost_mana,
            "desc": s.desc,
            "icon": s.icon,
            "effect": dict(s.effect),
            "situational": False,
        }
    return prog.get("custom_skills", {}).get(sid)


def learned_effects(prog: dict[str, Any], op: str) -> list[tuple[str, int, dict]]:
    """Return all learned (skill_id, rank, effect_dict) matching `op` across class + custom skills."""
    out = []
    for sid, entry in (prog.get("skills") or {}).items():
        sd = SKILL_BY_ID.get(sid)
        if sd and sd.effect.get("op") == op:
            out.append((sid, max(1, int(entry.get("rank", 1))), sd.effect))
    for sid, cs in (prog.get("custom_skills") or {}).items():
        eff = cs.get("effect") or {}
        if eff.get("op") == op:
            out.append((sid, max(1, int(cs.get("rank", 1))), eff))
    return out


def effective_abilities(
    base: dict[str, int],
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict[str, int]:
    prog = load_prog(ctx=ctx, session=session, store=store, pb=pb)
    out = dict(base)
    for k, v in (prog.get("stat_bonus") or {}).items():
        if k in out:
            out[k] = out[k] + int(v)
    # Living Legend keystone: every 4 achievements/custom skills grants +1 to all stats
    if has_skill(prog, "adv_legend_aura"):
        n_feats = len(prog.get("achievements") or {}) + len(prog.get("custom_skills") or {})
        bonus = min(4, n_feats // 4 + rank_bonus(skill_rank(prog, "adv_legend_aura"), 4))
        for k in out:
            out[k] += bonus
    # Glyph Sight: +2 INT/WIS (+ scaling)
    if has_skill(prog, "mag_glyph_sight"):
        b = 2 + rank_bonus(skill_rank(prog, "mag_glyph_sight"), 3)
        out["int"] = out.get("int", 10) + b
        out["wis"] = out.get("wis", 10) + b
    return out


def effective_max_hp(
    base_hp: int,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> int:
    prog = load_prog(ctx=ctx, session=session, store=store, pb=pb)
    lvl = max(1, int(prog.get("level", 1)))
    hp = int(base_hp) + (lvl - 1) * 2
    con_b = int((prog.get("stat_bonus") or {}).get("con", 0))
    hp += (con_b // 2) * max(1, lvl // 2 + 1)
    for _sid, r, eff in learned_effects(prog, "max_hp_bonus"):
        hp += round(int(eff.get("hp", 4)) * rank_mult(r))
    return max(base_hp, hp)


def _exclusive_conflict(prog: dict[str, Any], sd) -> str | None:
    """Return the conflicting already-learned skill id in the same exclusive fork group, if any."""
    eg = getattr(sd, "exclusive_group", None)
    if not eg:
        return None
    for other_id in prog.get("skills") or {}:
        if other_id == sd.id:
            continue
        other = SKILL_BY_ID.get(other_id)
        if other and other.exclusive_group == eg:
            return other_id
    return None


def can_learn(prog: dict[str, Any], sid: str) -> tuple[bool, str | None]:
    sd = SKILL_BY_ID.get(sid)
    if not sd:
        return False, "нет такого умения"
    if sid in prog.get("skills", {}):
        return False, "умение уже изучено"
    conflict = _exclusive_conflict(prog, sd)
    if conflict:
        return False, f"выбран другой путь развилки: «{SKILL_BY_ID[conflict].name}»"
    if int(prog.get("skill_points", 0)) < 1:
        return False, "нет свободных очков умений — повышай уровень или открывай достижения"
    if sd.requires:
        learned = prog.get("skills") or {}
        if not any(req in learned for req in sd.requires):
            req_names = ", ".join(SKILL_BY_ID[r].name for r in sd.requires if r in SKILL_BY_ID)
            return False, f"сначала изучи одно из: {req_names}"
    return True, None


def learn_skill(
    sid: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict[str, Any]:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    ok, err = can_learn(prog, sid)
    if not ok:
        return {"error": err}
    sd = SKILL_BY_ID[sid]
    prog["skill_points"] = int(prog.get("skill_points", 0)) - 1
    start_rank = 1
    if sd.tier == 1 and has_skill(prog, "adv_polymath") and prog.get("primary_class") not in (None, sd.cls):
        start_rank = 2
    prog["skills"][sid] = {"rank": start_rank, "use_xp": 0, "uses": 0, "insights": []}
    if not prog.get("primary_class"):
        prog["primary_class"] = sd.cls
    # Multiclass achievement check
    classes_taken = {SKILL_BY_ID[k].cls for k in prog["skills"] if k in SKILL_BY_ID}
    save_prog(prog, ctx=mctx)
    if len(classes_taken) >= 2:
        unlock_achievement("ach_multiclass", ctx=mctx)
    _pc_remember(f"освоил умение «{sd.name}» ({CLASS_BY_ID[sd.cls].name})", 0.6)
    return {"learned": sid, "name": sd.name, "rank": start_rank, "prog": prog_view(ctx=mctx)}


def spend_stat(
    stat: str,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict[str, Any]:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    stat_l = (stat or "").strip().lower()
    if stat_l not in _STATS:
        return {"error": "неизвестная характеристика"}
    prog = load_prog(ctx=mctx)
    if int(prog.get("stat_points", 0)) < 1:
        return {"error": "нет свободных очков характеристик"}
    prog["stat_points"] -= 1
    prog["stat_bonus"][stat_l] = int(prog["stat_bonus"].get(stat_l, 0)) + 1
    save_prog(prog, ctx=mctx)
    return {"stat": stat_l, "value": prog["stat_bonus"][stat_l], "prog": prog_view(ctx=mctx)}


def grant_xp(
    amount: int,
    reason: str = "",
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Award character XP; handle level-ups, +skill_point, +stat_point on even levels, +HP."""
    if amount <= 0:
        return []
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    old_lvl = max(1, int(prog.get("level", 1)))
    prog["xp"] = int(prog.get("xp", 0)) + int(amount)
    new_lvl, _into, _need = level_from_xp(prog["xp"])
    narr: list[str] = []
    if new_lvl > old_lvl:
        gained = new_lvl - old_lvl
        prog["level"] = new_lvl
        prog["skill_points"] = int(prog.get("skill_points", 0)) + gained
        stat_gain = sum(1 for lv in range(old_lvl + 1, new_lvl + 1) if lv % 2 == 0)
        prog["stat_points"] = int(prog.get("stat_points", 0)) + stat_gain
        extra = f" и +{stat_gain} к характеристике" if stat_gain else ""
        msg = f"Новый уровень ({new_lvl})! +{gained} очко умения{extra}."
        narr.append(msg)
        prog.setdefault("toasts", []).append({"kind": "level", "title": f"Уровень {new_lvl}", "text": msg, "icon": "laurel-crown"})
        _pc_remember(f"достиг {new_lvl}-го уровня" + (f" ({reason})" if reason else ""), 0.7)
        save_prog(prog, ctx=mctx)
        _pc_hp(delta=gained * 2)
    else:
        save_prog(prog, ctx=mctx)
    return narr


def record_skill_use(
    sid: str,
    xp_gain: int = 12,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Increment skill mastery XP from real usage; scales rank infinitely."""
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    entry = prog["skills"].get(sid) or prog["custom_skills"].get(sid)
    if entry is None:
        return []
    mult = 1.0
    if has_skill(prog, "adv_improviser"):
        mult += 0.35
    if has_skill(prog, "adv_legend_aura"):
        mult += min(0.5, len(prog.get("achievements") or {}) * 0.04)
    old_r, new_r = apply_skill_xp(entry, max(1, round(xp_gain * mult)))
    narr: list[str] = []
    if new_r > old_r:
        meta = skill_def_or_custom(prog, sid) or {"name": sid, "icon": "spark"}
        pct = rank_pct(new_r)
        msg = f"Умение «{meta['name']}» выросло до ранга {new_r} (+{pct}% к силе)!"
        narr.append(msg)
        prog.setdefault("toasts", []).append({"kind": "rank", "title": f"{meta['name']} · Ранг {new_r}", "text": f"Сила умения +{pct}%", "icon": meta["icon"]})
    save_prog(prog, ctx=mctx)
    if new_r >= 3:
        narr.extend(unlock_achievement("ach_skill_rank_3", ctx=mctx))
    if new_r >= 5:
        narr.extend(unlock_achievement("ach_skill_rank_5", ctx=mctx))
    if new_r >= 10:
        narr.extend(unlock_achievement("ach_skill_rank_10", ctx=mctx))
    return narr


def grant_skill_insight(
    sid: str | None,
    text: str,
    *,
    full_rank: bool = True,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Award an insight (озарение) to `sid` (or the most-used learned skill if sid is None)."""
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    all_entries = {**prog["skills"], **prog["custom_skills"]}
    if not all_entries:
        return []
    target_id = sid if sid in all_entries else max(all_entries, key=lambda k: int(all_entries[k].get("uses", 0)))
    entry = prog["skills"].get(target_id) or prog["custom_skills"].get(target_id)
    old_r, new_r = apply_skill_insight(entry, text, _gt(), full_rank=full_rank)
    meta = skill_def_or_custom(prog, target_id) or {"name": target_id, "icon": "light-bulb"}
    pct = rank_pct(new_r)
    msg = f"Инсайт! «{meta['name']}» → ранг {new_r} (+{pct}%): {text}"
    prog.setdefault("toasts", []).append({"kind": "insight", "title": f"Инсайт: {meta['name']}", "text": f"Ранг {old_r} → {new_r}: {text}", "icon": meta["icon"]})
    save_prog(prog, ctx=mctx)
    narr = [msg]
    narr.extend(unlock_achievement("ach_insight_first", ctx=mctx))
    if new_r >= 3:
        narr.extend(unlock_achievement("ach_skill_rank_3", ctx=mctx))
    if new_r >= 5:
        narr.extend(unlock_achievement("ach_skill_rank_5", ctx=mctx))
    if new_r >= 10:
        narr.extend(unlock_achievement("ach_skill_rank_10", ctx=mctx))
    return narr


def add_situational_skill(
    skill_dict: dict,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    sid = skill_dict["id"]
    if sid in prog["custom_skills"]:
        return grant_skill_insight(sid, "Повторное прозрение отточило этот приём.", full_rank=True, ctx=mctx)
    prog["custom_skills"][sid] = skill_dict
    msg = f"Рождено уникальное умение «{skill_dict['name']}» — {skill_dict['origin']}"
    prog.setdefault("toasts", []).append({"kind": "skill", "title": f"Новое умение: {skill_dict['name']}", "text": skill_dict["desc"], "icon": skill_dict["icon"]})
    save_prog(prog, ctx=mctx)
    _pc_remember(f"открыл уникальное умение «{skill_dict['name']}»", 0.85)
    narr = [msg]
    narr.extend(unlock_achievement("ach_forged_skill", ctx=mctx))
    return narr


def unlock_achievement(
    ach_id: str,
    *,
    custom: dict | None = None,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[str]:
    """Unlock an achievement (idempotent) and apply its real rewards (XP / skill point / item / skill / insight)."""
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    if ach_id in prog["achievements"]:
        return []
    if custom is not None:
        title = custom["title"]
        desc = custom["desc"]
        icon = custom["icon"]
        reward_text = custom.get("reward_text") or "+95 XP"
        prog["achievements"][ach_id] = {
            "gt": _gt(),
            "title": title,
            "desc": desc,
            "icon": icon,
            "reward_text": reward_text,
            "creative": True,
        }
        prog.setdefault("toasts", []).append({"kind": "achievement", "title": f"Достижение: {title}", "text": f"{desc} ({reward_text})", "icon": icon})
        save_prog(prog, ctx=mctx)
        narr = [f"✦ Достижение «{title}»: {desc}"]
        narr.extend(grant_xp(95, title, ctx=mctx))
        narr.extend(unlock_achievement("ach_creative_spark", ctx=mctx))
        return narr

    ad = ACHIEVEMENT_BY_ID.get(ach_id)
    if not ad:
        return []
    rew = ad.reward or {}
    parts: list[str] = []
    if rew.get("xp"):
        parts.append(f"+{rew['xp']} XP")
    if rew.get("skill_point"):
        parts.append(f"+{rew['skill_point']} очко умения")
    if rew.get("insight"):
        parts.append("инсайт")
    if rew.get("item"):
        parts.append(f"предмет «{rew['item']['name']}»")
    if rew.get("skill"):
        bp = make_blueprint_skill(rew["skill"])
        if bp:
            parts.append(f"умение «{bp['name']}»")
    reward_text = ", ".join(parts) or "слава"

    prog["achievements"][ach_id] = {
        "gt": _gt(),
        "title": ad.title,
        "desc": ad.desc,
        "icon": ad.icon,
        "reward_text": reward_text,
        "creative": False,
    }
    if rew.get("skill_point"):
        prog["skill_points"] = int(prog.get("skill_points", 0)) + int(rew["skill_point"])
    prog.setdefault("toasts", []).append({"kind": "achievement", "title": f"Достижение: {ad.title}", "text": f"{ad.desc} ({reward_text})", "icon": ad.icon})
    save_prog(prog, ctx=mctx)

    narr = [f"✦ Достижение «{ad.title}» ({reward_text})."]
    if rew.get("xp"):
        narr.extend(grant_xp(int(rew["xp"]), ad.title, ctx=mctx))
    if rew.get("insight"):
        narr.extend(grant_skill_insight(None, f"Озарение от подвига «{ad.title}»", full_rank=True, ctx=mctx))
    if rew.get("item"):
        from aidnd.server.play.mechanics.items import _put_item

        it = rew["item"]
        _put_item(
            f"ach|{ach_id}|{it['name']}",
            it["name"],
            it.get("kind", "misc"),
            tier=it.get("tier", "fine"),
            note=it.get("note", ad.title),
            holder="pc",
            ctx=mctx,
        )
        narr.append(f"В сумке появляется награда: «{it['name']}».")
    if rew.get("skill"):
        used_icons = {c.get("icon", "") for c in prog.get("custom_skills", {}).values()}
        bp = make_blueprint_skill(rew["skill"], used_icons=used_icons)
        if bp:
            narr.extend(add_situational_skill(bp, ctx=mctx))
    return narr


def bump_counter(
    key: str,
    delta: int = 1,
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> int:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    val = int(prog["counters"].get(key, 0)) + int(delta)
    prog["counters"][key] = val
    save_prog(prog, ctx=mctx)
    return val


def pop_toasts(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    toasts = list(prog.get("toasts") or [])
    if toasts:
        prog["toasts"] = []
        save_prog(prog, ctx=mctx)
    return toasts


def active_combat_skills(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> list[dict]:
    """List learned ACTIVE skills (class + situational) ready for the combat UI."""
    prog = load_prog(ctx=ctx, session=session, store=store, pb=pb)
    out = []
    for sid, entry in (prog.get("skills") or {}).items():
        sd = SKILL_BY_ID.get(sid)
        if not sd or sd.kind != "active":
            continue
        r = max(1, int(entry.get("rank", 1)))
        out.append(
            {
                "id": sd.id,
                "name": sd.name,
                "cls": sd.cls,
                "target": sd.target,
                "per_combat": sd.per_combat,
                "cost_mana": sd.cost_mana,
                "icon": sd.icon,
                "desc": sd.desc,
                "rank": r,
                "rank_pct": rank_pct(r),
                "situational": False,
            }
        )
    for sid, cs in (prog.get("custom_skills") or {}).items():
        if cs.get("kind") != "active":
            continue
        r = max(1, int(cs.get("rank", 1)))
        out.append(
            {
                "id": sid,
                "name": cs["name"],
                "cls": "situational",
                "target": cs.get("target", "foe"),
                "per_combat": int(cs.get("per_combat", 1)),
                "cost_mana": int(cs.get("cost_mana", 0)),
                "icon": cs["icon"],
                "desc": cs["desc"],
                "rank": r,
                "rank_pct": rank_pct(r),
                "situational": True,
            }
        )
    return out


def prog_view(
    *,
    session=None,
    store=None,
    pb=None,
    ctx: MechanicsContext | None = None,
) -> dict[str, Any]:
    """Complete JSON payload for the Hero, Skill Trees, Situational Skills & Achievements UI."""
    from aidnd.server.play.engine.pc.hero import _PC_CAP

    sess, st, cfg_pb, _wid = _ctx(ctx, session=session, store=store, pb=pb)
    mctx = MechanicsContext(sess, st, cfg_pb)
    prog = load_prog(ctx=mctx)
    lvl, into, need = level_from_xp(prog["xp"])
    eff_ab = effective_abilities(_PC_CAP.abilities, ctx=mctx)
    max_hp = effective_max_hp(cfg_pb["pc_max_hp"], ctx=mctx)

    learned = prog.get("skills") or {}
    nodes_by_cls: dict[str, list[dict]] = {c.id: [] for c in CLASSES}
    excl_groups: dict[str, dict[str, list[str]]] = {c.id: {} for c in CLASSES}
    for sd in ALL_SKILLS:
        entry = learned.get(sd.id)
        is_learned = entry is not None
        r = max(1, int(entry.get("rank", 1))) if is_learned else 0
        conflict_id = _exclusive_conflict(prog, sd)
        can, reason = can_learn(prog, sd.id)
        if sd.exclusive_group:
            excl_groups[sd.cls].setdefault(sd.exclusive_group, []).append(sd.id)
        nodes_by_cls[sd.cls].append(
            {
                "id": sd.id,
                "cls": sd.cls,
                "branch": sd.branch,
                "tier": sd.tier,
                "name": sd.name,
                "kind": sd.kind,
                "target": sd.target,
                "cost_mana": sd.cost_mana,
                "per_combat": sd.per_combat,
                "desc": sd.desc,
                "icon": sd.icon,
                "x": sd.x,
                "y": sd.y,
                "node_shape": sd.node_shape,
                "exclusive_group": sd.exclusive_group,
                "locked_by": conflict_id,
                "locked_by_name": SKILL_BY_ID[conflict_id].name if conflict_id else None,
                "requires": list(sd.requires),
                "learned": is_learned,
                "can_learn": can,
                "lock_reason": reason,
                "rank": r,
                "rank_pct": rank_pct(r) if is_learned else 0,
                "use_xp": int(entry.get("use_xp", 0)) if is_learned else 0,
                "use_need": skill_xp_needed(r) if is_learned else 0,
                "uses": int(entry.get("uses", 0)) if is_learned else 0,
                "insights": list(entry.get("insights") or []) if is_learned else [],
            }
        )

    custom_list = []
    for sid, cs in (prog.get("custom_skills") or {}).items():
        r = max(1, int(cs.get("rank", 1)))
        custom_list.append(
            {
                **cs,
                "id": sid,
                "rank": r,
                "rank_pct": rank_pct(r),
                "use_need": skill_xp_needed(r),
            }
        )

    unlocked = prog.get("achievements") or {}
    ach_list = []
    for ad in ALL_ACHIEVEMENTS:
        u = unlocked.get(ad.id)
        if ad.hidden and not u:
            ach_list.append(
                {
                    "id": ad.id,
                    "title": "Скрытое деяние",
                    "desc": "Соверши нечто особенное, чтобы раскрыть.",
                    "category": ad.category,
                    "icon": "padlock",
                    "unlocked": False,
                    "hidden": True,
                }
            )
            continue
        ach_list.append(
            {
                "id": ad.id,
                "title": ad.title,
                "desc": ad.desc,
                "category": ad.category,
                "icon": ad.icon,
                "unlocked": bool(u),
                "gt": (u or {}).get("gt"),
                "reward_text": (u or {}).get("reward_text") or "",
                "creative": False,
            }
        )
    for aid, u in unlocked.items():
        if aid not in ACHIEVEMENT_BY_ID:
            ach_list.append(
                {
                    "id": aid,
                    "title": u.get("title", "Творческий подвиг"),
                    "desc": u.get("desc", ""),
                    "category": "legend",
                    "icon": u.get("icon", "star"),
                    "unlocked": True,
                    "gt": u.get("gt"),
                    "reward_text": u.get("reward_text", ""),
                    "creative": True,
                }
            )

    return {
        "level": lvl,
        "xp": prog["xp"],
        "xp_into": into,
        "xp_need": need,
        "skill_points": int(prog.get("skill_points", 0)),
        "stat_points": int(prog.get("stat_points", 0)),
        "primary_class": prog.get("primary_class"),
        "abilities": eff_ab,
        "stat_bonus": prog["stat_bonus"],
        "max_hp": max_hp,
        "classes": [
            {
                "id": c.id,
                "name": c.name,
                "epithet": c.epithet,
                "color": c.color,
                "icon": c.icon,
                "branches": list(c.branches),
                "desc": c.desc,
                "learned_count": sum(1 for n in nodes_by_cls[c.id] if n["learned"]),
                "nodes": nodes_by_cls[c.id],
                "exclusives": [pair for pair in excl_groups[c.id].values() if len(pair) == 2],
            }
            for c in CLASSES
        ],
        "custom_skills": custom_list,
        "achievements": ach_list,
        "achievements_unlocked": len(unlocked),
        "achievements_total": len(ALL_ACHIEVEMENTS) + sum(1 for k in unlocked if k not in ACHIEVEMENT_BY_ID),
    }
