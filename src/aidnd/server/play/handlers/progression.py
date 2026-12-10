"""Progression domain endpoints: hero sheet, 6 class trees, infinite skill mastery,
1,800+ SVG icon atlas, situational skills, and achievements."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import Response

from aidnd.progression.icons import atlas_count, render_svg, search_icons
from aidnd.progression.state import (
    learn_skill,
    pop_toasts,
    prog_view,
    spend_stat,
)
from aidnd.server.play.engine.core import _gt, _pc_hp, router
from aidnd.server.play.engine.world import _play


@router.get("/api/play/progression")
def get_progression():
    _play()
    return {
        **prog_view(),
        "hp": _pc_hp(),
        "atlas_count": atlas_count(),
        "toasts": pop_toasts(),
        "gt": _gt(),
    }


@router.post("/api/play/skill/learn")
async def api_learn_skill(request: Request):
    _play()
    sid = str((await request.json()).get("skill") or "")
    res = learn_skill(sid)
    if res.get("error"):
        return res
    return {**res, "hp": _pc_hp(), "toasts": pop_toasts(), "gt": _gt()}


@router.post("/api/play/stat/spend")
async def api_spend_stat(request: Request):
    _play()
    stat = str((await request.json()).get("stat") or "")
    res = spend_stat(stat)
    if res.get("error"):
        return res
    return {**res, "hp": _pc_hp(), "toasts": pop_toasts(), "gt": _gt()}


@router.get("/api/play/icons")
def api_search_icons(q: str = "", cat: str = "", limit: int = 60, offset: int = 0):
    return search_icons(q=q, cat=cat, limit=limit, offset=offset)


@router.get("/api/play/icon/{slug}.svg")
def api_icon_svg(slug: str, color: str = "#e9e6dd"):
    svg = render_svg(slug, color=color)
    if not svg:
        return Response(status_code=404)
    return Response(
        content=svg,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/api/play/toasts")
def api_toasts():
    _play()
    return {"toasts": pop_toasts()}
