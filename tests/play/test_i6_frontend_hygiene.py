"""Regression tests for I6: frontend XSS/state hygiene and SVG XML escaping."""

from __future__ import annotations

from pathlib import Path

from aidnd.worldgen.floorplan import plan_location, plan_svg

WEB_DIR = Path(__file__).resolve().parents[2] / "src" / "aidnd" / "server" / "web"


def test_play_html_frontend_hygiene():
    html_src = (WEB_DIR / "play.html").read_text(encoding="utf-8")
    # setView must NOT clobber body.className (which wipes the 'busy' turn-lock class)
    assert "document.body.className='view-'+name" not in html_src
    # No unescaped r.error or r.moved into push()
    assert "push('sys',r.error)" not in html_src
    assert "'Ты доходишь до «'+(r.moved" not in html_src
    # No unsafe inline JS string interpolation in onclick for dynamic IDs
    assert "openNpcCard('${n.id}')" not in html_src
    assert "acceptContract('${ct.id}'" not in html_src
    assert "toggleDela('${esc(d.cid)}')" not in html_src
    assert "learnGlyph('${gid}'" not in html_src
    assert "marketTrade('buy','${esc(x.key)}')" not in html_src
    # showDice clears previous interval
    assert "clearInterval(showDice._iv)" in html_src
    # marketTrade preserves coin formatting via setCoins()
    assert "$('coins').textContent=r.coins" not in html_src
    # reactLive is allowed during dialogue mode too
    assert "if(mode!=='explore'||LIVEBUSY)return;" not in html_src


def test_citydebug_html_has_esc_helper():
    src = (WEB_DIR / "citydebug.html").read_text(encoding="utf-8")
    assert "const esc =" in src


def test_svg_builders_escape_angle_brackets():
    data = {
        "name": "Трактир <script>&'\"",
        "size": "medium",
        "zones": [
            {"id": "z1", "name": "Стойка <img onerror=1>", "kind": "counter", "post": "бар<x>", "objects": []},
        ],
    }
    plan = plan_location(data, seed_key="esc-test")
    svg = plan_svg(plan)
    assert "<img" not in svg
    assert "&lt;img" in svg
    assert "&lt;x&gt;" in svg
