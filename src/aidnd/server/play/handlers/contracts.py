"""Contract HTTP endpoints (/ad_take, /contract_accept, /contracts) and shared accept path.

Key functions
-------------
ad_take(request) -> dict : Take a town bulletin board ad into active contracts.
_accept_summary(ct) -> str : Russian-first journal/memory summary line on accept.
_accept_contract(cid, ct) -> str | None : Shared accept path for private offers and public postings.
contract_accept(request) -> dict : Accept a privately offered NPC contract.
contracts_list() -> dict : List active (with multi-step progress) and recent done contracts.
"""

from __future__ import annotations

from fastapi import Request

from aidnd.server.play.engine.core import (
    _S,
    _pc_remember,
    router,
)
from aidnd.server.play.engine.worldbuild.assembly import _play
from aidnd.server.play.mechanics.contracts import _ct_cur, _ct_steps


def _w():
    """Facade hook so tests monkeypatching engine.world._store/_wid keep working."""
    from aidnd.server.play.engine import world

    return world


_KIND_RU = {
    "bring": "принести",
    "deliver": "доставить",
    "visit": "посетить",
    "befriend": "подружиться",
    "dead": "устранить",
}


def _accept_summary(ct: dict) -> str:
    """Russian-first accept line: emergent (sift) contracts speak through their own pitch;
    improvised ones get a Russian kind word and drop the want part when there is none."""
    giver_name = ct.get("giver_name", "")
    pitch = (ct.get("pitch") or "").strip()
    if pitch:
        return f"взялся за дело для {giver_name}: {pitch[:120]}"
    kind_ru = _KIND_RU.get(ct.get("kind"), ct.get("kind") or "")
    want = ct.get("want") or ct.get("target_name")
    where = ct.get("where") or ""
    out = f"взялся за дело для {giver_name}: {kind_ru}"
    if want:
        out += f" — {want}"
    if where:
        out += f" ({where})"
    return out


def _accept_contract(cid: str, ct: dict) -> str | None:
    """Shared accept path (offered/board): flips status→active, bumps sift arc to 'active',
    hands over an immediate delivery package, and writes the one true journal/remember line."""
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    data = {k: v for k, v in ct.items() if k not in ("id", "status")}
    if ct.get("src") == "sift":
        data["arc"] = {"beat": "active"}
    store.save_contract(wid, cid, "active", data)
    handed = []
    for st_step in _ct_steps(ct):
        if st_step.get("kind") == "deliver" and st_step.get("deliver_item"):
            store.inv_move(wid, st_step["deliver_item"], "pc")
            handed.append(f"«{st_step.get('want') or ct.get('want') or 'посылка'}»")
    note = f"{', '.join(handed)} ложится в твою сумку — доставь по адресу." if handed else None
    summary = _accept_summary(ct)
    _pc_remember(summary, 0.6, about=[ct["giver"]])
    from aidnd.server.play.engine.journal import j_beat

    j_beat(cid, "accept", {
        "kind": ct.get("kind"), "want": ct.get("want"), "target_name": ct.get("target_name"),
        "where": ct.get("where", ""), "reward": ct.get("reward"),
        "giver_name": ct.get("giver_name") or _S["people"][ct["giver"]].name,
    })
    return note


@router.post("/api/play/ad_take")
async def ad_take(request: Request):
    _play()
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    aid = (await request.json()).get("id")
    ct = next((c for c in store.contracts(wid, "board") if c["id"] == aid), None)
    if not ct:
        return {"error": "этого объявления уже нет"}
    note = _accept_contract(aid, ct)
    return {"taken": True, "note": note}


@router.post("/api/play/contract_accept")
async def contract_accept(request: Request):
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    cid = (await request.json()).get("id")
    ct = next((c for c in store.contracts(wid, "offered") if c["id"] == cid), None)
    if not ct:
        return {"error": "уговора нет"}
    note = _accept_contract(cid, ct)
    return {"accepted": True, "note": note}


@router.get("/api/play/contracts")
def contracts_list():
    _play()
    wmod = _w()
    store, wid = wmod._store(), wmod._wid()
    active = []
    for ct in store.contracts(wid, "active"):
        steps = _ct_steps(ct)
        if len(steps) > 1:
            cur = _ct_cur(ct)
            ct = {
                **ct,
                "step_n": ct.get("step", 0) + 1,
                "step_total": len(steps),
                "kind": cur.get("kind"),
                "want": cur.get("want"),
                "target_name": cur.get("target_name"),
                "target": cur.get("target"),
                "where": cur.get("where", ""),
            }
        active.append(ct)
    return {"active": active, "done": store.contracts(wid, "done")[-3:]}
