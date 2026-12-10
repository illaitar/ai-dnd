"""Curated 1,800+ RPG SVG icon atlas loader, tag search, and inline SVG renderer."""

from __future__ import annotations

import gzip
import json
import os
import re
from collections.abc import Iterable

_ATLAS_PATH = os.path.join(os.path.dirname(__file__), "..", "content", "icons", "atlas.json.gz")
_CACHE: dict | None = None


def load_atlas() -> dict:
    """Lazy-load and cache the gzipped RPG SVG icon atlas."""
    global _CACHE
    if _CACHE is None:
        with gzip.open(_ATLAS_PATH, "rt", encoding="utf-8") as f:
            _CACHE = json.load(f)
    return _CACHE


def atlas_count() -> int:
    return len(load_atlas()["icons"])


def atlas_categories() -> dict[str, int]:
    counts: dict[str, int] = {}
    for meta in load_atlas()["icons"].values():
        c = meta["c"]
        counts[c] = counts.get(c, 0) + 1
    return dict(sorted(counts.items()))


def get_icon(slug: str) -> dict | None:
    if not slug:
        return None
    return load_atlas()["icons"].get(slug)


def render_svg(slug: str, *, color: str = "currentColor", cls: str = "") -> str | None:
    """Render an atlas icon as a clean transparent-background SVG string."""
    meta = get_icon(slug)
    if not meta:
        return None
    paths = "".join(f'<path d="{p}"/>' for p in meta["p"])
    cls_attr = f' class="{cls}"' if cls else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" '
        f'fill="{color}"{cls_attr}>{paths}</svg>'
    )


def search_icons(q: str = "", cat: str = "", limit: int = 60, offset: int = 0) -> dict:
    """Search the icon atlas by substring/tokens and optional category."""
    icons = load_atlas()["icons"]
    toks = [t for t in re.split(r"[\s,_-]+", (q or "").strip().lower()) if t]
    cat_l = (cat or "").strip().lower()
    matched = []
    for slug, meta in icons.items():
        if cat_l and meta["c"] != cat_l:
            continue
        if toks:
            hay = slug + " " + " ".join(meta["t"])
            if not all(t in hay for t in toks):
                continue
        matched.append((slug, meta))
    matched.sort(key=lambda x: x[0])
    total = len(matched)
    page = matched[max(0, offset) : max(0, offset) + max(1, min(200, limit))]
    return {
        "total": total,
        "count": len(icons),
        "categories": atlas_categories(),
        "items": [
            {"id": slug, "cat": meta["c"], "tags": meta["t"], "paths": meta["p"]}
            for slug, meta in page
        ],
    }


def pick_icon(
    keywords: Iterable[str],
    *,
    category: str | None = None,
    exclude: set[str] | None = None,
    fallback: str = "crossed-swords",
) -> str:
    """Deterministically pick the highest-matching valid icon slug from the atlas."""
    icons = load_atlas()["icons"]
    excl = exclude or set()
    kws = [str(k).strip().lower() for k in keywords if str(k).strip()]
    # Exact slug hit first
    for k in kws:
        if k in icons and k not in excl:
            return k
    best_slug = None
    best_score = -1
    for slug, meta in sorted(icons.items()):
        if slug in excl:
            continue
        score = 0
        if category and meta["c"] == category:
            score += 2
        hay = slug + " " + " ".join(meta["t"])
        for k in kws:
            if k == slug:
                score += 10
            elif k in meta["t"]:
                score += 5
            elif k in hay:
                score += 3
        if score > best_score:
            best_score = score
            best_slug = slug
    if best_slug and best_score > 0:
        return best_slug
    if fallback in icons and fallback not in excl:
        return fallback
    return next((s for s in sorted(icons) if s not in excl), next(iter(icons)))
