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
    # U1: leaving magic view stops the candle melt timer
    assert "VIEW==='magic'&&name!=='magic'" in html_src and "stopMelt()" in html_src
    # U2: renderBag syncs visible left-column inventory (#invlist)
    assert "renderInv();" in html_src.split("function renderBag()")[1].split("}")[0]
    # U3: NPC card offers a direct talk CTA and Escape closes open overlays
    assert "talkFromCard(" in html_src
    assert "'newworldwrap','npcwrap','mktwrap','parchwrap','invwrap','fatwrap'" in html_src
    # U4: viewback visible in journal mode too
    assert "body.view-journal #viewback" in html_src
    # U5: dynamic weather element (no hardcoded <span>дождь</span>) and custom new-world modal
    assert "<span>дождь</span>" not in html_src
    assert 'id="weather"' in html_src
    assert 'id="newworldwrap"' in html_src
    # U6-U7: bounded locard + responsive mobile layout + pointer events for map panning
    assert "max-height:30vh" in html_src
    assert "@media (max-width:960px)" in html_src
    assert "pointerdown" in html_src
    # U9: safe dataset quoting for watch fight action
    assert "freeAct('нападаю на '+this.dataset.nm)" in html_src
    # Live browser audit regressions: focus modes scope only .stage columns (never hide .top .right),
    # NPC card passes id so "Поговорить" CTA appears, and indoor mode hides outdoor legend/zoom.
    assert "body.view-map .stage > .right" in html_src
    assert "body.view-map .right," not in html_src
    assert "renderNpcCard(d,id)" in html_src
    assert "#mapwrap.is-inside .legend{display:none}" in html_src


def test_landing_and_login_share_revachol_palette():
    for fname in ("landing.html", "login.html"):
        src = (WEB_DIR / fname).read_text(encoding="utf-8")
        assert "--bg:#0e1413" in src
        assert "--gold:#c9a24e" in src
        assert "/static/style.css" not in src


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
