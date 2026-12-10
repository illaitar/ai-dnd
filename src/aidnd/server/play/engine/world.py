"""Thin compatibility facade over the split live-scene, worldbuild, scene, loop, and contract
modules (docs/structure.md).

The old 1,576-line megafile has moved into:
  - `loop/live/` (`build`, `conductor`, `gossip`, `trade`, `helpers`)
  - `handlers/contracts.py` (`/ad_take`, `/contract_accept`, `/contracts`)

All public/internal symbols remain re-exported here so existing imports and test monkeypatches
continue to work unchanged.
"""

from __future__ import annotations

from aidnd.mind.llm_agent import (
    apply_actions as apply_actions,
)
from aidnd.mind.llm_agent import (
    decide_hybrid as decide_hybrid,
)
from aidnd.mind.llm_agent import (
    plan_agenda as plan_agenda,
)
from aidnd.server.play.engine.core import (
    _S as _S,
)
from aidnd.server.play.engine.core import (
    PB as PB,
)
from aidnd.server.play.engine.core import (
    PLAYER as PLAYER,
)
from aidnd.server.play.engine.core import (
    _display as _display,
)
from aidnd.server.play.engine.core import (
    _here_settled as _here_settled,
)
from aidnd.server.play.engine.core import (
    _model as _model,
)
from aidnd.server.play.engine.core import (
    _store as _store,
)
from aidnd.server.play.engine.core import (
    _wid as _wid,
)
from aidnd.server.play.engine.loop.live import (
    _LIVE_GAP as _LIVE_GAP,
)
from aidnd.server.play.engine.loop.live import (
    _MUST_WHY as _MUST_WHY,
)
from aidnd.server.play.engine.loop.live import (
    _NEED_ITEM as _NEED_ITEM,
)
from aidnd.server.play.engine.loop.live import (
    _PC_SAID_TIER as _PC_SAID_TIER,
)
from aidnd.server.play.engine.loop.live import (
    _RU_COUNT as _RU_COUNT,
)
from aidnd.server.play.engine.loop.live import (
    _SQUALOR_HINTS as _SQUALOR_HINTS,
)
from aidnd.server.play.engine.loop.live import (
    _accrue_familiarity as _accrue_familiarity,
)
from aidnd.server.play.engine.loop.live import (
    _active_budget as _active_budget,
)
from aidnd.server.play.engine.loop.live import (
    _activity_of as _activity_of,
)
from aidnd.server.play.engine.loop.live import (
    _afford_need as _afford_need,
)
from aidnd.server.play.engine.loop.live import (
    _body_attention as _body_attention,
)
from aidnd.server.play.engine.loop.live import (
    _body_faction as _body_faction,
)
from aidnd.server.play.engine.loop.live import (
    _body_power as _body_power,
)
from aidnd.server.play.engine.loop.live import (
    _churn_items as _churn_items,
)
from aidnd.server.play.engine.loop.live import (
    _gname as _gname,
)
from aidnd.server.play.engine.loop.live import (
    _gossip as _gossip,
)
from aidnd.server.play.engine.loop.live import (
    _greet_impulse as _greet_impulse,
)
from aidnd.server.play.engine.loop.live import (
    _greeted_toward as _greeted_toward,
)
from aidnd.server.play.engine.loop.live import (
    _idle_ambient as _idle_ambient,
)
from aidnd.server.play.engine.loop.live import (
    _live_affordances as _live_affordances,
)
from aidnd.server.play.engine.loop.live import (
    _live_build as _live_build,
)
from aidnd.server.play.engine.loop.live import (
    _live_tick as _live_tick,
)
from aidnd.server.play.engine.loop.live import (
    _market_view as _market_view,
)
from aidnd.server.play.engine.loop.live import (
    _npc_surface as _npc_surface,
)
from aidnd.server.play.engine.loop.live import (
    _npc_trade_step as _npc_trade_step,
)
from aidnd.server.play.engine.loop.live import (
    _overheard as _overheard,
)
from aidnd.server.play.engine.loop.live import (
    _pc_heard as _pc_heard,
)
from aidnd.server.play.engine.loop.live import (
    _pc_said_impulse as _pc_said_impulse,
)
from aidnd.server.play.engine.loop.live import (
    _pick_newcomer as _pick_newcomer,
)
from aidnd.server.play.engine.loop.live import (
    _pick_rumor as _pick_rumor,
)
from aidnd.server.play.engine.loop.live import (
    _player_in_scene as _player_in_scene,
)
from aidnd.server.play.engine.loop.live import (
    _ru_count as _ru_count,
)
from aidnd.server.play.engine.loop.live import (
    _salient as _salient,
)
from aidnd.server.play.engine.loop.live import (
    _select_actors as _select_actors,
)
from aidnd.server.play.engine.loop.live import (
    _seller_good as _seller_good,
)
from aidnd.server.play.engine.loop.live import (
    _work_lift as _work_lift,
)
from aidnd.server.play.engine.loop.routine import _apply_routine as _apply_routine
from aidnd.server.play.engine.loop.routine import _world_events as _world_events
from aidnd.server.play.engine.loop.tick import _world_tick as _world_tick
from aidnd.server.play.engine.loop.tick import _world_tick_fast as _world_tick_fast
from aidnd.server.play.engine.scene.view import _scene_ambient as _scene_ambient
from aidnd.server.play.engine.scene.view import _scene_dict as _scene_dict
from aidnd.server.play.engine.scene.view import _scene_extras as _scene_extras
from aidnd.server.play.engine.scene.view import _scene_folk as _scene_folk
from aidnd.server.play.engine.scene.view import _scene_locinfo as _scene_locinfo
from aidnd.server.play.engine.scene.view import _scene_rooms as _scene_rooms
from aidnd.server.play.engine.scene.vision import _look_key as _look_key
from aidnd.server.play.engine.scene.vision import _looked_level as _looked_level
from aidnd.server.play.engine.scene.vision import _watch_check as _watch_check
from aidnd.server.play.engine.worldbuild.assembly import _fill_from_pool as _fill_from_pool
from aidnd.server.play.engine.worldbuild.assembly import _play as _play
from aidnd.server.play.engine.worldbuild.assembly import _settle_fresh as _settle_fresh
from aidnd.server.play.engine.worldbuild.building import (
    _building_containers as _building_containers,
)
from aidnd.server.play.engine.worldbuild.building import _building_keys as _building_keys
from aidnd.server.play.engine.worldbuild.building import _building_rooms as _building_rooms
from aidnd.server.play.engine.worldbuild.building import _res_binfo as _res_binfo
from aidnd.server.play.engine.worldbuild.geom import _build_geom as _build_geom
from aidnd.server.play.engine.worldbuild.geom import _scene_zones as _scene_zones
from aidnd.server.play.engine.worldbuild.jobs import _WORKCAP as _WORKCAP
from aidnd.server.play.engine.worldbuild.jobs import _assign_key_buildings as _assign_key_buildings
from aidnd.server.play.engine.worldbuild.jobs import _plan_jobs as _plan_jobs
from aidnd.server.play.engine.worldbuild.person import _person_from_row as _person_from_row
from aidnd.server.play.engine.worldbuild.population import _households as _households
from aidnd.server.play.engine.worldbuild.population import _reclass_note as _reclass_note
from aidnd.server.play.engine.worldbuild.population import _restore_placed as _restore_placed
from aidnd.server.play.engine.worldbuild.population import _surname as _surname
from aidnd.server.play.engine.worldbuild.population import _topup_dependents as _topup_dependents
from aidnd.server.play.engine.worldbuild.ties import _weave_locals as _weave_locals
from aidnd.server.play.engine.worldbuild.ties import _weave_ties as _weave_ties
from aidnd.server.play.handlers.contracts import (
    _KIND_RU as _KIND_RU,
)
from aidnd.server.play.handlers.contracts import (
    _accept_contract as _accept_contract,
)
from aidnd.server.play.handlers.contracts import (
    _accept_summary as _accept_summary,
)
from aidnd.server.play.handlers.contracts import (
    ad_take as ad_take,
)
from aidnd.server.play.handlers.contracts import (
    contract_accept as contract_accept,
)
from aidnd.server.play.handlers.contracts import (
    contracts_list as contracts_list,
)
