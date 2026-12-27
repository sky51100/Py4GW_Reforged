from __future__ import annotations

import math
import os
import time
import traceback
from collections.abc import Callable

import PyImGui
import PySystem

from Py4GWCoreLib import (
    ActionQueueManager, Agent, AgentArray, ConsoleLog, GLOBAL_CACHE, Map, Party, Player, Routines,
)
from Py4GWCoreLib.BottingTree import BottingTree
from Py4GWCoreLib.botting_tree_src.account_config import BottingTreeAccountConfig
from Py4GWCoreLib.Inventory import Inventory
from Py4GWCoreLib.Item import Item
from Py4GWCoreLib.ItemArray import ItemArray
from Py4GWCoreLib.Skillbar import SkillBar
from Py4GWCoreLib.enums import Range, Weapon
from Py4GWCoreLib.enums_src.Model_enums import ModelID
from Py4GWCoreLib.enums_src.Hero_enums import HeroType
from Py4GWCoreLib.py4gwcorelib_src.BehaviorTree import BehaviorTree
from Py4GWCoreLib.py4gwcorelib_src.Settings import Settings
from Py4GWCoreLib.py4gwcorelib_src.system_settings.loot_filters.controller import LootFilters
from Py4GWCoreLib.routines_src.BehaviourTrees import BT as RoutinesBT
from Sources.ApoSource.ApoBottingLib import wrappers as BT

MODULE_NAME = "Raptor Farm BT"
MODULE_CATEGORY = "Automation"
MODULE_TAGS = ["Farm", "Raptor", "XP", "BT", "Hard Mode"]
MODULE_DESCRIPTION = "Experimental solo R/W HM Raptor XP farm with one R/P hero, explicit EoE placement and bounded recovery."
MODULE_ICON = "Assets\\Textures\\Skill_Icons\\[464] - Edge of Extinction.jpg"
INI_PATH = "Widgets/Automation/Bots/Farmers/Raptor_Farm_BT.ini"

RATA_SUM = 640
RIVEN_EARTH = 501
PLAYER_TEMPLATE = "OgETQ5aeTS4gmUlZUrvIvYHMmE"
HERO_TEMPLATE = "OgkjYxXjJPQndMP2ETvvx1YAA"
DEFAULT_HERO_ID = int(HeroType.PyreFierceshot.value)
RANGER_HERO_IDS = frozenset((
    int(HeroType.AcolyteJin.value),
    int(HeroType.MagridTheSly.value),
    DEFAULT_HERO_ID,
))
HERO_JOIN_TIMEOUT = 12.0
HERO_BUILD_TIMEOUT = 8.0
PLAYER_ATTRIBUTES = {20: 12, 21: 9, 23: 9}
HERO_ATTRIBUTES = {22: 12, 23: 3, 38: 12}
LOOT_APPEARANCE_GRACE = 3.0
LOOT_STABLE_CLEAR = 1.5
LOOT_TIMEOUT = 60.0
# Skill IDs decoded from the templates; never reuse the AutoIt W/N slot order.
WHIRLING_DEFENSE, IAU, PROTECTORS_DEFENSE, SOLDIERS_DEFENSE = 450, 2356, 810, 1699
WARY_STANCE, HUNDRED_BLADES, WHIRLWIND_ATTACK, FINISH_HIM = 377, 381, 2107, 2353
PLAYER_SKILLS = (WHIRLING_DEFENSE, IAU, PROTECTORS_DEFENSE, SOLDIERS_DEFENSE,
                 HUNDRED_BLADES, WARY_STANCE, WHIRLWIND_ATTACK, FINISH_HIM)
EOE, FALL_BACK, INCOMING, MAKE_HASTE, STAND_YOUR_GROUND = 464, 1595, 1596, 1591, 1589
HERO_SKILLS = (464, 1595, 1596, 1574, 1780, 1591, 1589, 0)

# Waypoints from the supplied Raptor.au3 W/N route. The R/W EoE placement and
# earlier spike location are experimental. Both are deliberately exposed here.
OUTPOST_APPROACH = (19649.0, 16791.0)
OUTPOST_EXIT = (20084.0, 16854.0)
CAVE_APPROACH = (-21975.0, -7372.0)
CAVE_ENTRY = (-21213.0, -8134.0)
BEFORE_PULL = (-20613.0, -9529.0)
SPIRIT_POINT = (-21116.0, -9267.0)
HERO_RETREAT = (-19972.0, -6728.0)
PULL_ROUTE = [(-19750.0, -10735.0), (-19766.0, -11315.0),
              (-20572.0, -12201.0), (-21010.0, -12151.0),
              (-22000.0, -11877.0)]
SPIKE_POINT = (-22780.0, -11949.0)
EOE_RANGE = 3500.0  # Reforged Feb 2026 nature ritual range
HERO_SAFE_DISTANCE = 5100.0
MIN_PACK = 20
COMPLETE_KILLS = 30
MAX_CONSECUTIVE_FAILURES = 3
DEATH_CONFIRM_SECONDS = 1.25
PLAYER_DATA_TIMEOUT = 6.0
RETURN_STEP = "Return to Rata Sum"
SCROLLS: tuple[tuple[str, int], ...] = (
    ("None", 0),
    ("Adventurer's Insight (+50% XP)", int(ModelID.Scroll_Of_Adventurers_Insight.value)),
    ("Hero's Insight (+100% XP)", int(ModelID.Scroll_Of_Heros_Insight.value)),
    ("Berserker's Insight (XP cap applies)", int(ModelID.Scroll_Of_Berserkers_Insight.value)),
)
NS = BehaviorTree.NodeState


class FarmState:
    # Py4GW executes scripts without necessarily registering a module in sys.modules.
    # Avoid dataclasses reflection on postponed annotations in this loader.
    def __init__(self) -> None:
        self.active: bool = False
        self.step: str = "Idle"
        self.run_started: float = 0.0
        self.session_started: float = 0.0
        self.elapsed_seconds: float = 0.0
        self.xp_start: int = 0
        self.earned_start: int = 0
        self.xp_last: int = 0
        self.earned_last: int = 0
        self.attempts: int = 0
        self.completed: int = 0
        self.incomplete: int = 0
        self.deaths: int = 0
        self.consecutive_failures: int = 0
        self.xp: int = 0
        self.skill_points: int = 0
        self.last_xp: int = 0
        self.last_skill_points: int = 0
        self.last_seconds: float = 0.0
        self.last_kills: int = 0
        self.best_seconds: float = 0.0
        self.scrolls_used: int = 0
        self.spirit_id: int = 0
        self.hero_distance: float = 0.0
        self.spirit_distance: float = 0.0
        self.peak_pack: int = 0
        self.boss_seen: bool = False
        self.boss_cleared: bool = False
        self.clear_ok: bool = False
        self.recovery_requested: bool = False
        self.stop_reason: str = ""
        self.last_failure: str = ""
        self.session_scroll: int = 0
        self.session_loot: bool = True
        self.templates_loaded: bool = False
        self.health_pending_since: float = 0.0
        self.health_pending_kind: str = ""
        self.last_health_detail: str = ""


state = FarmState()
botting_tree: BottingTree | None = None
settings: Settings | None = None
scroll_choice = 0
loot_enabled = True


def _log(message: str, warning: bool = False) -> None:
    ConsoleLog(MODULE_NAME, message, PySystem.Console.MessageType.Warning if warning else PySystem.Console.MessageType.Info)


def _now() -> float:
    return time.monotonic()


def _hero_roster() -> list:
    return list(Party.GetHeroes() or [])


def _hero_roster_ids() -> tuple[int, ...]:
    ids: list[int] = []
    for hero in _hero_roster():
        raw = getattr(hero, "hero_id", 0)
        if hasattr(raw, "GetID"):
            raw = raw.GetID()
        ids.append(int(raw or 0))
    return tuple(ids)


def _hero_id() -> int:
    aid = int(Party.Heroes.GetHeroAgentIDByPartyPosition(1) or 0)
    if aid:
        return aid
    # In outposts a hero's agent may be missing even while the party record
    # exists. Only use this fallback for our sole local hero.
    heroes = _hero_roster()
    return int(getattr(heroes[0], "agent_id", 0) or 0) if len(heroes) == 1 else 0


def _hero_bar() -> tuple[int, ...]:
    return tuple(int(getattr(getattr(skill, "id", None), "id", 0) or 0)
                 for skill in (SkillBar.GetHeroSkillbar(1) or []))


def _player_bar() -> tuple[int, ...]:
    return tuple(int(SkillBar.GetSkillIDBySlot(i)) for i in range(1, 9))


def _field() -> bool:
    return Map.IsExplorable() and Map.GetMapID() == RIVEN_EARTH


def _player_health_snapshot() -> tuple[str, str]:
    """Distinguish a missing/stale agent read from an actual local death.

    Agent.IsDead includes several corpse/health heuristics; do not infer death
    from a false IsValid or a transient zero health sample.
    """
    pid = int(Player.GetAgentID() or 0)
    if not pid:
        return "unknown", "player AgentID is temporarily unavailable"
    living = Agent.GetLivingAgentByID(pid)
    if living is None:
        return "unknown", f"agent={pid}: living agent data unavailable"
    hp = float(living.hp)
    max_hp = float(living.max_hp)
    dead_flag = bool(living.is_dead)
    dead_map = bool(living.is_dead_by_type_map)
    detail = f"agent={pid}, hp={hp:.4f}, max_hp={max_hp:.0f}, dead_flag={dead_flag}, dead_map={dead_map}"
    if not math.isfinite(hp) or not math.isfinite(max_hp) or max_hp <= 0.0:
        return "unknown", detail
    if hp > 0.0001:
        # Positive local HP is evidence against a death, even if a stale
        # corpse/type-map flag happens to be set for one frame.
        return "alive", detail
    if dead_flag or dead_map:
        return "dead_candidate", detail
    return "unknown", detail


def _reset_health_monitor() -> None:
    state.health_pending_since = 0.0
    state.health_pending_kind = ""
    state.last_health_detail = ""


def _poll_player_health() -> str:
    """Return alive, pending, dead, or unavailable after continuous evidence."""
    kind, detail = _player_health_snapshot()
    now = _now()
    state.last_health_detail = detail
    if kind == "alive":
        if state.health_pending_kind:
            _log(f"Player health read recovered during {state.step}: {detail}.")
        _reset_health_monitor()
        state.last_health_detail = detail
        return "alive"
    if kind != state.health_pending_kind:
        state.health_pending_kind = kind
        state.health_pending_since = now
        _log(f"Waiting for reliable player health during {state.step}: {kind}; {detail}.", True)
    elapsed = now - state.health_pending_since
    if kind == "dead_candidate" and elapsed >= DEATH_CONFIRM_SECONDS:
        return "dead"
    if kind == "unknown" and elapsed >= PLAYER_DATA_TIMEOUT:
        return "unavailable"
    return "pending"


def _party_ok() -> bool:
    return (Party.IsPartyLeader() and Party.GetPlayerCount() == 1 and
            Party.GetHeroCount() == 1 and Party.GetHenchmanCount() == 0)


def _sample_progress() -> None:
    if not state.active or not Map.IsMapReady():
        return
    xp = Player.GetExperience()
    _, earned = Player.GetSkillPointData()
    # Ignore transient zero values during a map load.
    if xp >= state.xp_last:
        state.xp += xp - state.xp_last
        state.xp_last = xp
    if earned >= state.earned_last:
        state.skill_points += earned - state.earned_last
        state.earned_last = earned


def _start_session() -> None:
    state.active = True
    state.session_started = _now()
    state.xp_last = Player.GetExperience()
    _, state.earned_last = Player.GetSkillPointData()
    state.session_scroll = scroll_choice
    state.session_loot = loot_enabled
    state.templates_loaded = False
    _reset_health_monitor()
    state.stop_reason = ""
    state.recovery_requested = False
    state.consecutive_failures = 0
    _log("Session started. Solo account; native hero micro only.")


def _start_attempt() -> NS:
    state.run_started = _now()
    _reset_health_monitor()
    state.attempts += 1
    state.xp_start = state.xp
    state.earned_start = state.skill_points
    state.last_kills = 0
    state.spirit_id = 0
    state.hero_distance = 0.0
    state.spirit_distance = 0.0
    state.peak_pack = 0
    state.boss_seen = False
    state.boss_cleared = False
    state.clear_ok = False
    state.recovery_requested = False
    state.last_failure = ""
    return NS.SUCCESS


def _finish_attempt() -> NS:
    if not state.run_started:
        return NS.SUCCESS
    _sample_progress()
    state.last_seconds = _now() - state.run_started
    state.last_xp = max(0, state.xp - state.xp_start)
    state.last_skill_points = max(0, state.skill_points - state.earned_start)
    if state.clear_ok:
        state.completed += 1
        state.consecutive_failures = 0
        if not state.best_seconds or state.last_seconds < state.best_seconds:
            state.best_seconds = state.last_seconds
    else:
        state.incomplete += 1
        state.consecutive_failures += 1
    _log(f"Run {state.attempts}: {'complete' if state.clear_ok else 'incomplete'}, "
         f"kills={state.last_kills}, XP={state.last_xp}, skill points={state.last_skill_points}, "
         f"time={state.last_seconds:.1f}s", not state.clear_ok)
    state.run_started = 0.0
    if state.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
        state.stop_reason = f"Stopped after {MAX_CONSECUTIVE_FAILURES} incomplete runs. Last issue: {state.last_failure}"
    return NS.SUCCESS


def _fail(reason: str, *, recover: bool) -> None:
    if state.recovery_requested or state.stop_reason:
        return
    state.last_failure = reason
    _log(reason, True)
    if recover and state.run_started:
        state.clear_ok = False
        state.recovery_requested = True
    else:
        state.stop_reason = reason


class _GuardedStep(BehaviorTree.Node):
    """Keep the planner from endlessly retrying a failed step at the same spot."""

    def __init__(self, name: str, factory: Callable[[], BehaviorTree], timeout: float,
                 field_only: bool = False, recover: bool = False):
        super().__init__(name=name, node_category="decorator")
        self._factory = factory
        self._timeout = timeout
        self._field_only = field_only
        self._recover = recover
        self._child: BehaviorTree | None = None
        self._started: float = 0.0

    def _tick_impl(self) -> NS:
        if state.step != self.name:
            state.step = self.name
            _log(f"Step: {self.name}.")
        if state.stop_reason or state.recovery_requested:
            return NS.RUNNING
        if self._field_only and not _field():
            _fail(f"{self.name}: wrong map.", recover=self._recover)
            return NS.RUNNING
        if not self._child:
            self._child = self._factory()
            self._started = _now()
        self._child.root.blackboard = self.blackboard
        self._child.blackboard = self.blackboard
        result = self._child.tick()
        if result == NS.FAILURE or (result == NS.RUNNING and _now() - self._started > self._timeout):
            detail = state.last_failure if self._recover else ""
            reason = f"{self.name}: {'timeout' if result == NS.RUNNING else 'failed'}"
            _fail(f"{reason}. {detail}" if detail else reason, recover=self._recover)
            return NS.RUNNING
        return result

    def get_children(self) -> list[BehaviorTree.Node]:
        return [self._child.root] if self._child is not None else []

    def reset(self) -> None:
        if self._child is not None:
            self._child.reset()
        self._child = None
        self._started = 0.0
        super().reset()


def _guard(name: str, factory: Callable[[], BehaviorTree], timeout: float = 30.0,
           field: bool = False, recover: bool = False) -> BehaviorTree:
    return BehaviorTree(_GuardedStep(name, factory, timeout, field, recover))


def _action(name: str, action: Callable[[], NS]) -> BehaviorTree:
    return BehaviorTree(BehaviorTree.ActionNode(name=name, action_fn=action))


def _wait_until(name: str, predicate: Callable[[], bool]) -> BehaviorTree:
    return _action(name, lambda: NS.SUCCESS if predicate() else NS.RUNNING)


def _move(point: tuple[float, float], tolerance: float = 60.0) -> BehaviorTree:
    return RoutinesBT.Movement.Move(x=point[0], y=point[1], tolerance=tolerance,
                                    timeout_ms=15000, pause_on_combat=False,
                                    avoid_obstacles=False, pause_on_combat_stance=False,
                                    allow_waypoint_jitter=False)


def _validate_player(*, in_outpost: bool = False) -> NS:
    # Never teleport or rebuild a team containing other real players.
    if not Party.IsPartyLeader() or Party.GetPlayerCount() != 1:
        _fail("Start on your Ranger as solo party leader (no other human players). Party not modified.", recover=False)
        return NS.FAILURE
    if Agent.GetProfessionIDs(Player.GetAgentID())[0] != 2 or Agent.GetLevel(Player.GetAgentID()) != 20:
        _fail("A level 20 primary Ranger is required.", recover=False)
        return NS.FAILURE
    if in_outpost and (not Map.IsOutpost() or Map.GetMapID() != RATA_SUM):
        _fail("Party setup is only allowed in Rata Sum.", recover=False)
        return NS.FAILURE
    if in_outpost and not Party.IsHardModeUnlocked():
        _fail("Hard Mode is not unlocked.", recover=False)
        return NS.FAILURE
    items, capacity = Inventory.GetInventorySpace()
    if capacity - items < 3 and state.session_loot:
        _fail("Fewer than 3 free inventory slots. Empty your bags and restart.", recover=False)
        return NS.FAILURE
    return NS.SUCCESS


def _report_weapon_in_field() -> NS:
    # Agent weapon data may be unavailable or stale in an outpost. Check after
    # zoning instead, and treat it as a diagnostic so it cannot block a correctly
    # equipped player. The farm still requires a sword/shield in the active set.
    try:
        weapon_id, weapon_name = Agent.GetWeaponType(Player.GetAgentID())
        if int(weapon_id) == int(Weapon.Sword.value):
            _log(f"Weapon check: {weapon_name} ({weapon_id}).")
        else:
            _log(
                f"Weapon check: API reports {weapon_name} ({weapon_id}); "
                "verify the active sword/shield set. Continuing.",
                True,
            )
    except Exception as exc:
        _log(f"Weapon check unavailable: {exc}. Verify sword/shield manually; continuing.", True)
    return NS.SUCCESS


def _ranger_hero_ready() -> bool:
    # Validate roster membership, not the explorable-only living-agent data.
    if not _party_ok():
        return False
    ids = _hero_roster_ids()
    if len(ids) != 1:
        return False
    if ids[0] in RANGER_HERO_IDS:
        return True
    aid = _hero_id()
    return bool(aid and Agent.GetProfessionIDs(aid)[0] == 2)


def _wait_for_ranger_party() -> BehaviorTree:
    started = 0.0
    last_snapshot: tuple | None = None

    def tick() -> NS:
        nonlocal started, last_snapshot
        now = _now()
        started = started or now
        snapshot = (Party.GetPlayerCount(), Party.GetHeroCount(),
                    Party.GetHenchmanCount(), _hero_roster_ids())
        if _ranger_hero_ready():
            _log(f"Ranger hero ready: roster={snapshot[3]}; loading hero template next.")
            return NS.SUCCESS
        if snapshot != last_snapshot:
            _log(f"Waiting for hero: players={snapshot[0]}, heroes={snapshot[1]}, "
                 f"henchmen={snapshot[2]}, hero IDs={snapshot[3]}.")
            last_snapshot = snapshot
        if now - started >= HERO_JOIN_TIMEOUT:
            _fail(f"Ranger hero did not join. Party={snapshot}. Make sure Pyre is unlocked.", recover=False)
            return NS.FAILURE
        return NS.RUNNING

    return _action("Wait for Ranger hero party record", tick)


def _player_template_ok() -> bool:
    return (
        _player_bar() == PLAYER_SKILLS
        and Agent.GetProfessionIDs(Player.GetAgentID()) == (2, 1)
        and Agent.GetAttributesDict(Player.GetAgentID()) == PLAYER_ATTRIBUTES
    )


def _hero_template_ok() -> bool:
    # The skillbar itself is the reliable outpost-side verification.
    return _hero_bar() == HERO_SKILLS


def _wait_for_hero_build() -> BehaviorTree:
    started = 0.0

    def tick() -> NS:
        nonlocal started
        now = _now()
        started = started or now
        bar = _hero_bar()
        if bar == HERO_SKILLS:
            _log("Hero R/P skillbar verified.")
            return NS.SUCCESS
        if now - started < HERO_BUILD_TIMEOUT:
            return NS.RUNNING
        if not any(bar):
            # Some clients expose no hero bar in an outpost. The load was
            # dispatched; perform the definitive check at explorable entry.
            _log("Hero skillbar not readable in outpost; will verify on entering Riven Earth.", True)
            return NS.SUCCESS
        _fail(f"Hero template did not match after load. Actual slots: {bar}. Expected: {HERO_SKILLS}.", recover=False)
        return NS.FAILURE

    return _action("Verify loaded R/P skillbar", tick)


def _verify_field_hero() -> BehaviorTree:
    started = 0.0

    def tick() -> NS:
        nonlocal started
        now = _now()
        started = started or now
        aid = _hero_id()
        bar = _hero_bar()
        if _ranger_hero_ready() and aid and Agent.IsValid(aid) and bar == HERO_SKILLS:
            prof = Agent.GetProfessionIDs(aid)
            attrs = Agent.GetAttributesDict(aid)
            if prof == (2, 9) and (not attrs or attrs == HERO_ATTRIBUTES):
                if not attrs:
                    _log("Hero base attributes unavailable; the R/P skillbar is correct. Verify Domptage manually.", True)
                else:
                    _log(f"Hero R/P template and base attributes verified: {attrs}.")
                return NS.SUCCESS
        if now - started >= HERO_BUILD_TIMEOUT:
            state.last_failure = (f"Field hero verification failed: agent={aid}, roster={_hero_roster_ids()}, "
                                  f"skills={bar}, expected={HERO_SKILLS}.")
            _log(state.last_failure, True)
            return NS.FAILURE
        return NS.RUNNING

    return _action("Verify hero in explorable map", tick)


def _load_player_build() -> BehaviorTree:
    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        if state.templates_loaded and _player_template_ok():
            return BT.Succeeder("Player template already correct")
        return BT.Sequence("Load R/W skills and attributes", children=[
            BT.LoadSkillbar(PLAYER_TEMPLATE, log=True), BT.Wait(700),
            _wait_until("Confirm R/W profession, skills and base attributes", _player_template_ok),
        ])
    return BT.Subtree("Set player template", choose)


def _setup_party() -> BehaviorTree:
    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        if _validate_player(in_outpost=True) != NS.SUCCESS:
            return _action("Party setup blocked", lambda: NS.FAILURE)
        if _ranger_hero_ready():
            return BT.Sequence("Existing solo Ranger hero retained", children=[_wait_for_ranger_party()])
        state.templates_loaded = False
        _log("Building dedicated farm party: player + Pyre Fierceshot.")
        # Do not leave an already-empty party. Use the same native LoadParty
        # operation as CreateParty, but without an unnecessary LeaveParty.
        if Party.GetHeroCount() == 0 and Party.GetHenchmanCount() == 0:
            create = RoutinesBT.Party.LoadParty(hero_ids=[DEFAULT_HERO_ID], henchman_ids=[], log=True)
        else:
            create = BT.CreateParty(hero_ids=[DEFAULT_HERO_ID], henchman_ids=[], multibox_invite=False, log=True)
        return BT.Sequence("Create solo R/P hero party", children=[
            create, BT.Wait(500), _wait_for_ranger_party(),
        ])
    return BT.Subtree("Set up Ranger hero party", choose)


def _load_hero_build() -> BehaviorTree:
    def mark_loaded() -> NS:
        state.templates_loaded = True
        return NS.SUCCESS

    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        children: list[BehaviorTree | BehaviorTree.Node] = []
        if not state.templates_loaded or not _hero_template_ok():
            _log(f"Loading R/P hero template into hero slot 1: {HERO_TEMPLATE}")
            children.extend([BT.LoadHeroSkillbar(1, HERO_TEMPLATE, log=True), BT.Wait(700)])
        children.extend([
            _wait_for_hero_build(),
            _action("Mark templates loaded", mark_loaded),
        ])
        return BT.Sequence("Load and verify R/P skills and attributes", children=children)
    return BT.Subtree("Set hero template", choose)


def _hero_setup(*, in_field: bool = False) -> NS:
    hid = _hero_id()
    if not _ranger_hero_ready():
        state.last_failure = "Ranger hero is missing from party."
        return NS.FAILURE
    if not hid or (in_field and not Agent.IsValid(hid)):
        if not in_field:
            _log("Hero agent not yet available in outpost; applying skill locks upon map entry.", True)
            return NS.SUCCESS
        state.last_failure = "Hero agent unavailable in explorable map."
        return NS.FAILURE
    # Lock all eight native slots irrespective of cached skillbar visibility.
    for slot in range(1, 9):
        result = GLOBAL_CACHE.Party.Heroes.SetSkillAIEnabled(hid, slot, False)
        if result is False:
            if not in_field:
                _log("Hero skill locks unavailable in outpost; retrying on map entry.", True)
                return NS.SUCCESS
            state.last_failure = f"Could not lock native hero skill slot {slot}."
            return NS.FAILURE
    GLOBAL_CACHE.Party.Heroes.SetHeroBehavior(hid, 2)
    GLOBAL_CACHE.Party.Heroes.UnflagAllHeroes()
    _log(f"Hero native skill AI disabled; avoid mode (agent={hid}).")
    return NS.SUCCESS


def _farm_ai_off() -> NS:
    """Atomic switch: don't leave HeroAI enabled between BT ticks."""
    tree = ensure_botting_tree()
    tree.DisableLooting()
    tree.DisableHeadlessHeroAI(reset_runtime=True)
    # Match the WoC scoped combat restoration, after headless is disabled.
    tree.EnableCombat()
    return NS.SUCCESS


def _loot_ai_on() -> NS:
    """Same headless loot owner as WoC, applied in one action/tick."""
    if not state.session_loot:
        return NS.FAILURE
    tree = ensure_botting_tree()
    # Enabling/resetting HeroAI can reset combat to enabled. Disable combat
    # after that reset and BEFORE the next service tick, not in another node.
    tree.EnableHeadlessHeroAI(reset_runtime=True)
    tree.DisableCombat()
    tree.EnableLooting()
    return NS.SUCCESS


def _prepare() -> BehaviorTree:
    return BT.Sequence("Prepare Rata Sum", children=[
        _action("Validate solo player before travel", lambda: _validate_player()),
        ensure_botting_tree().Config.Pacifist(
            account_isolation=True, multi_account=False, auto_loot=False,
            resurrection_scroll=False, pause_on_danger=False,
        ),
        BT.Travel(target_map_id=RATA_SUM, log=True), BT.WaitForMapLoad(RATA_SUM),
        _action("Validate solo player in Rata Sum", lambda: _validate_player(in_outpost=True)),
        _load_player_build(),
        _setup_party(),
        _load_hero_build(),
        _action("Disable hero autonomous skill usage", lambda: _hero_setup()),
        BT.Wait(700),
        BT.SetHardMode(True, log=True), _wait_until("Confirm Hard Mode", Party.IsHardMode),
        _action("Begin attempt", _start_attempt),
    ])


def _activate_scroll() -> BehaviorTree:
    model = SCROLLS[state.session_scroll][1]
    sent_at = 0.0
    initial_count = 0

    def tick() -> NS:
        nonlocal sent_at, initial_count
        if not model:
            return NS.SUCCESS
        if sent_at:
            if Inventory.GetModelCount(model) < initial_count:
                state.scrolls_used += 1
                return NS.SUCCESS
            if _now() - sent_at > 3.0:
                _log("XP scroll use not confirmed; continuing without another attempt.", True)
                return NS.SUCCESS
            return NS.RUNNING
        initial_count = Inventory.GetModelCount(model)
        if initial_count <= 0:
            _log("Selected XP scroll is missing; continuing without a scroll.", True)
            return NS.SUCCESS
        for item_id in ItemArray.GetItemArray(ItemArray.CreateBagList(1, 2, 3, 4)):
            if Item.GetModelID(item_id) == model:
                Inventory.UseItem(item_id)
                sent_at = _now()
                return NS.RUNNING
        _log("Selected XP scroll not found in regular bags.", True)
        return NS.SUCCESS

    return _action("Use one XP scroll", tick)


def _hero_cast(skill_id: int, target_player: bool = False) -> BehaviorTree:
    def cast() -> NS:
        hid = _hero_id()
        bar = _hero_bar()
        if not hid or Agent.IsDead(hid) or skill_id not in bar:
            return NS.FAILURE
        slot = bar.index(skill_id) + 1
        SkillBar.HeroUseSkill(Player.GetAgentID() if target_player else 0, slot, 1)
        return NS.SUCCESS
    return _action(f"Hero cast {skill_id}", cast)


def _flag_hero(point: tuple[float, float]) -> BehaviorTree:
    return RoutinesBT.Party.FlagHero(1, *point, log=True)


def _spirit_ids() -> set[int]:
    # Neutral nature rituals are included in the global agent array; do not
    # rely on the pet/spirit filtered array to contain neutral spirits.
    return {aid for aid in AgentArray.GetAgentArray()
            if Agent.IsLiving(aid) and Agent.IsSpirit(aid) and not Agent.IsDead(aid)}


def _place_spirit() -> BehaviorTree:
    existing: set[int] | None = None
    sent = 0.0
    caster_xy: tuple[float, float] | None = None

    def cast_and_confirm() -> NS:
        nonlocal existing, sent, caster_xy
        hid = _hero_id()
        if not hid or Agent.IsDead(hid):
            return NS.FAILURE
        xy = Agent.GetXY(hid)
        if sent == 0.0:
            if math.dist(xy, SPIRIT_POINT) > 100.0 or Agent.IsMoving(hid):
                return NS.RUNNING
            bar = _hero_bar()
            if EOE not in bar:
                return NS.FAILURE
            existing = _spirit_ids()
            caster_xy = xy
            SkillBar.HeroUseSkill(0, bar.index(EOE) + 1, 1)
            sent = _now()
            return NS.RUNNING
        if caster_xy is not None and existing is not None:
            candidates = [aid for aid in _spirit_ids() - existing
                          if math.dist(Agent.GetXY(aid), caster_xy) <= 300.0]
            if candidates:
                # EoE is the only ritual enabled by this one-hero setup.
                aid = min(candidates, key=lambda a: math.dist(Agent.GetXY(a), caster_xy))
                state.spirit_id = aid
                state.spirit_distance = math.dist(Agent.GetXY(aid), SPIKE_POINT)
                if state.spirit_distance > EOE_RANGE - 150.0:
                    _log(f"Spirit too far from spike point: {state.spirit_distance:.0f}u.", True)
                    return NS.FAILURE
                _log(f"Spirit detected: agent={aid}, spike distance={state.spirit_distance:.0f}u.")
                return NS.SUCCESS
        if _now() - sent >= 8.0:
            _log("No new spirit detected after EoE cast.", True)
            return NS.FAILURE
        return NS.RUNNING

    return BT.Sequence("Place and confirm Edge of Extinction", children=[
        _flag_hero(SPIRIT_POINT), _action("Confirm new spirit and range", cast_and_confirm),
        _hero_cast(MAKE_HASTE, True), BT.Wait(250), _hero_cast(STAND_YOUR_GROUND, True),
        BT.Wait(250), _flag_hero(HERO_RETREAT),
    ])


def _spirit_ok() -> bool:
    aid = state.spirit_id
    if not aid or not Agent.IsValid(aid) or Agent.IsDead(aid):
        return False
    state.spirit_distance = math.dist(Agent.GetXY(aid), Player.GetXY())
    return state.spirit_distance <= EOE_RANGE


def _hero_clear() -> bool:
    hid = _hero_id()
    if not hid or not Agent.IsValid(hid) or Agent.IsDead(hid):
        return False
    state.hero_distance = math.dist(Agent.GetXY(hid), Player.GetXY())
    return state.hero_distance >= HERO_SAFE_DISTANCE


def _raptors(radius: float = 1200.0) -> list[int]:
    return [aid for aid in Routines.Agents.GetFilteredEnemyArray(*Player.GetXY(), radius)
            if Agent.GetProfessionIDs(aid)[0] == 7 and Agent.GetLevel(aid) in (25, 30)]


def _boss(foes: list[int]) -> int:
    return next((aid for aid in foes if Agent.HasBossGlow(aid) and Agent.GetLevel(aid) == 30), 0)


def _ready(skill: int) -> bool:
    slot = GLOBAL_CACHE.SkillBar.GetSlotBySkillID(skill)
    return bool(slot and Routines.Checks.Skills.IsSkillIDReady(skill) and
                Routines.Checks.Skills.HasEnoughEnergy(Player.GetAgentID(), skill) and
                Routines.Checks.Skills.HasEnoughAdrenalineBySlot(slot))


def _cast(skill: int, target: int = 0) -> bool:
    if (not _ready(skill) or Agent.IsCasting(Player.GetAgentID())
            or not ActionQueueManager().IsEmpty("ACTION")):
        return False
    slot = GLOBAL_CACHE.SkillBar.GetSlotBySkillID(skill)
    GLOBAL_CACHE.SkillBar.UseSkill(slot, target_agent_id=target, aftercast_delay=150)
    return True


def _pull() -> BehaviorTree:
    # Pull in the authored order, with no combat pause or automatic HeroAI.
    return BT.Sequence("Ball the raptors", children=[
        BT.CastSkillID(WHIRLING_DEFENSE, aftercast_delay_ms=200),
        *[_move(point, 65.0) for point in PULL_ROUTE],
        _move(SPIKE_POINT, 40.0),
    ])


def _combat() -> BehaviorTree:
    started = 0.0
    next_action = 0.0
    close_since = 0.0
    clear_since = 0.0
    phase = "prepare"
    phase_at = 0.0
    last_attack = 0.0
    boss_agent = 0
    iau_sent = False

    def tick() -> NS:
        nonlocal started, next_action, close_since, clear_since, phase, phase_at, last_attack, boss_agent, iau_sent
        now = _now()
        if not started:
            started = now
        state.last_kills = max(state.last_kills, int(Map.GetFoesKilled()))
        foes = _raptors()
        adjacent = [aid for aid in foes if math.dist(Agent.GetXY(aid), Player.GetXY()) <= 210.0]
        state.peak_pack = max(state.peak_pack, len(foes))
        seen = _boss(foes)
        if seen:
            boss_agent = seen
            state.boss_seen = True
        if boss_agent and Agent.IsValid(boss_agent) and Agent.IsDead(boss_agent):
            state.boss_cleared = True
        if not foes and state.peak_pack:
            if not clear_since:
                clear_since = now
            if now - clear_since >= 1.0:
                state.clear_ok = state.last_kills >= COMPLETE_KILLS and state.boss_cleared
                if not state.clear_ok:
                    state.last_failure = f"Partial clear: {state.last_kills} kills, boss dead={state.boss_cleared}."
                return NS.SUCCESS
        else:
            clear_since = 0.0
        if now - started > 38.0:
            state.last_failure = f"Combat deadline: {state.last_kills} kills, {len(foes)} nearby Raptors remain."
            return NS.FAILURE
        if phase != "cleanup" and not _spirit_ok():
            state.last_failure = "Edge of Extinction missing or outside 3500u range."
            return NS.FAILURE
        if now < next_action:
            return NS.RUNNING
        if phase == "prepare":
            # Protector's Defense ends when we move; activate only at the spike point.
            if not iau_sent and _cast(IAU):
                iau_sent = True
                next_action = now + 0.25
                return NS.RUNNING
            if _cast(PROTECTORS_DEFENSE):
                phase = "wait_pack"
                phase_at = now
                next_action = now + 0.25
            elif now - started > 3.0:
                phase = "wait_pack"
                phase_at = now
            return NS.RUNNING
        if phase == "wait_pack":
            # The hero retreats while we pull. Never begin the spike while the
            # hero is still in compass range.
            if not _hero_clear():
                if now - phase_at > 5.0:
                    state.last_failure = f"Hero not out of compass range ({state.hero_distance:.0f}u)."
                    return NS.FAILURE
                return NS.RUNNING
            if len(adjacent) >= MIN_PACK:
                close_since = close_since or now
            else:
                close_since = 0.0
            if (close_since and now - close_since >= 0.5) or now - phase_at >= 3.5:
                if len(adjacent) < 8:
                    state.last_failure = f"Pack too small at spike: {len(adjacent)} adjacent."
                    return NS.FAILURE
                phase = "hundred_blades"
            return NS.RUNNING
        if phase == "hundred_blades":
            if _cast(HUNDRED_BLADES):
                phase = "wary"
                next_action = now + 0.35
            return NS.RUNNING
        if phase == "wary":
            if _cast(WARY_STANCE):
                phase = "spike"
                phase_at = now
                next_action = now + 0.15
            return NS.RUNNING
        if phase == "spike":
            if adjacent and _ready(WHIRLWIND_ATTACK):
                target = min(adjacent, key=lambda aid: math.dist(Agent.GetXY(aid), Player.GetXY()))
                if _cast(WHIRLWIND_ATTACK, target):
                    phase = "cleanup"
                    phase_at = now
                    next_action = now + 0.75
                return NS.RUNNING
            # Wary Stance generates adrenaline by blocking attack skills. A
            # regular attack is permitted, but avoid using another skill early.
            if adjacent and now - last_attack >= 1.0:
                Player.Interact(adjacent[0], False)
                last_attack = now
            if now - phase_at >= 4.0:
                phase = "cleanup"
            return NS.RUNNING
        # Finish surviving boss or small stragglers and keep the defensive stance up.
        if seen and Agent.GetHealth(seen) < 0.5 and _cast(FINISH_HIM, seen):
            next_action = now + 0.75
        elif adjacent and _cast(WHIRLWIND_ATTACK, adjacent[0]):
            next_action = now + 0.75
        elif Agent.GetHealth(Player.GetAgentID()) < 0.6 and _cast(SOLDIERS_DEFENSE):
            next_action = now + 0.25
        elif foes and _cast(HUNDRED_BLADES):
            next_action = now + 0.3
        elif foes and now - last_attack >= 1.0:
            target = seen if seen and seen in adjacent else (adjacent[0] if adjacent else foes[0])
            Player.Interact(target, False)
            last_attack = now
        return NS.RUNNING

    return _action("R/W Hundred Blades / EoE spike", tick)


def _wait_for_requested_loot() -> BehaviorTree:
    started = 0.0
    clear_since = 0.0
    seen = False

    def tick() -> NS:
        nonlocal started, clear_since, seen
        now = _now()
        started = started or now
        tree = ensure_botting_tree()
        if not tree.IsHeadlessHeroAIEnabled() or tree.IsCombatEnabled() or not tree.IsLootingEnabled():
            state.last_failure = "Headless loot policy was changed during the loot phase."
            return NS.FAILURE
        try:
            wanted = [int(aid) for aid in LootFilters().GetLootArray(Range.Earshot.value) if int(aid or 0) > 0]
        except Exception as exc:
            clear_since = 0.0
            if now - started >= LOOT_TIMEOUT:
                state.last_failure = f"LootFilter unavailable: {exc}"
                return NS.FAILURE
            return NS.RUNNING
        if wanted:
            if not seen:
                _log(f"LootFilter requested {len(wanted)} eligible ground item(s).")
            seen = True
            clear_since = 0.0
        else:
            clear_since = clear_since or now
            if (seen or now - started >= LOOT_APPEARANCE_GRACE) and now - clear_since >= LOOT_STABLE_CLEAR:
                return NS.SUCCESS
        if now - started >= LOOT_TIMEOUT:
            state.last_failure = f"Loot deadline reached: {len(wanted)} requested item(s) remain."
            return NS.FAILURE
        return NS.RUNNING

    return _action("Wait For LootFilter Requested Loot", tick)


def _loot() -> BehaviorTree:
    if not state.session_loot:
        return BT.Succeeder("XP only")
    return BT.Sequence("Loot using only headless HeroAI", children=[
        _action("Enable headless loot, disable combat", _loot_ai_on),
        _wait_for_requested_loot(),
        _action("Disable headless HeroAI and loot", _farm_ai_off),
    ])


def _return_outpost() -> BehaviorTree:
    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        if Map.IsOutpost() and Map.GetMapID() == RATA_SUM:
            return BT.Succeeder("Already at Rata Sum")
        # Do not send /resign from an unrelated map. In Riven use the same
        # return mechanism as the other BTs; map travel is bounded fallback.
        travel = BT.Sequence("Travel fallback", children=[BT.Travel(target_map_id=RATA_SUM), BT.WaitForMapLoad(RATA_SUM)])
        if _field():
            return BT.Selector(name="Resign or travel", children=[
                BT.Resign(wait_for_map_load=True, target_map_id=RATA_SUM, multi_account=False, timeout_ms=18000, log=True),
                travel,
            ])
        return travel
    return BT.Sequence("Return with HeroAI disabled", children=[
        _action("Ensure HeroAI and loot disabled before return", _farm_ai_off),
        BT.Subtree("Return to farm outpost", choose),
    ])


def get_execution_steps() -> list[tuple[str, Callable[[], BehaviorTree]]]:
    steps = [
        ("Initialize Bot", lambda: _guard("Initialize Bot", _prepare, 90.0)),
        ("Enter Riven Earth", lambda: _guard("Enter Riven Earth", lambda: BT.Sequence("Enter", children=[
            BT.Move(OUTPOST_APPROACH, pause_on_combat=False, tolerance=100.0),
            BT.MoveAndExitMap(OUTPOST_EXIT, target_map_id=RIVEN_EARTH), BT.Wait(1200),
            _wait_until("Confirm HM field", lambda: _field() and Party.IsHardMode()),
            _action("Report active weapon (non-blocking)", _report_weapon_in_field),
            _verify_field_hero(),
            _action("Disable native hero skill AI in field", lambda: _hero_setup(in_field=True)),
            BT.Wait(700),
        ]), 45.0, recover=True)),
        ("XP Scroll", lambda: _guard("XP Scroll", _activate_scroll, 5.0, True, True)),
        ("Approach Cave", lambda: _guard("Approach Cave", lambda: BT.Sequence("Approach", children=[
            _hero_cast(FALL_BACK), BT.Wait(150), _move(CAVE_APPROACH, 100.0),
            _hero_cast(INCOMING), BT.Wait(150), _move(CAVE_ENTRY, 90.0),
            _move(BEFORE_PULL, 80.0),
        ]), 32.0, True, True)),
        ("Place EoE and retreat hero", lambda: _guard("Place EoE and retreat hero", _place_spirit, 20.0, True, True)),
        ("Gather Raptors", lambda: _guard("Gather Raptors", _pull, 40.0, True, True)),
        ("Clear Raptors", lambda: _guard("Clear Raptors", _combat, 42.0, True, True)),
        ("Loot", lambda: _guard("Loot", _loot, LOOT_TIMEOUT + 5.0, True, True)),
        (RETURN_STEP, lambda: _guard(RETURN_STEP, _return_outpost, 55.0)),
        ("Record Run", lambda: _action("Record XP and skill points", _finish_attempt)),
    ]
    return steps


def ensure_botting_tree() -> BottingTree:
    global botting_tree
    if botting_tree is None:
        botting_tree = BottingTree.Create(
            MODULE_NAME, main_routine=get_execution_steps(), routine_name="RaptorSequence",
            repeat=True, reset=False, pause_on_combat=False, pause_planner_on_combat=False,
            pause_planner_on_looting=False, multi_account=False, isolation_enabled=True,
            account_config=BottingTreeAccountConfig(isolation_enabled=True, sync_party_isolation=False),
            auto_loot=False,
            configure_fn=lambda tree: tree.Config.ConfigureUpkeep(
                looting_enabled=False, auto_inventory_handler_enabled=False,
                consumable_upkeeps=[], enable_party_wipe_recovery=False,
                deactivate_widget_list=["HeroAI"], restore_widget_states_on_stop=True,
            ),
        )
        # Start with headless off; the native widget policy owns its saved state.
        # Do not call DisableHeroAITree() here: it only builds a BT node.
        botting_tree.headless_heroai_enabled = False
        botting_tree.SetHeroAIStateLogging(False)
    return botting_tree


def _draw_config() -> None:
    global scroll_choice, loot_enabled
    tree = ensure_botting_tree()
    if tree.IsStarted():
        PyImGui.text_wrapped("Stop the BT to change options. Scroll and loot settings are locked for this session.")
    else:
        index = PyImGui.combo("XP scroll", scroll_choice, [label for label, _ in SCROLLS])
        index = max(0, min(len(SCROLLS) - 1, index))
        if index != scroll_choice:
            scroll_choice = index
            if settings is not None:
                settings.set("Farm", "scroll", scroll_choice)
        new_loot = PyImGui.checkbox("Loot (active loot filters)", loot_enabled)
        if new_loot != loot_enabled:
            loot_enabled = new_loot
            if settings is not None:
                settings.set("Farm", "loot", loot_enabled)
    PyImGui.text_wrapped("Start as a solo level-20 Ranger. The bot travels to Rata Sum, loads skills and base attributes, retains a sole Ranger hero or creates a party with Pyre. Equip sword/shield manually; hero Beast Mastery 16 recommended.")
    PyImGui.text_wrapped("HeroAI stays OFF while farming. Optional loot uses headless HeroAI with combat OFF and the active LootFilter.")
    PyImGui.text_wrapped("Experimental: EoE placement, pull and spike must be validated in the game. Stop after three consecutive incomplete runs. No selling or automatic restocking.")
    PyImGui.text(f"R/W: {PLAYER_TEMPLATE}")
    PyImGui.text(f"Hero R/P: {HERO_TEMPLATE}")


def _draw_stats() -> None:
    PyImGui.text(f"Step: {state.step}")
    PyImGui.text(f"Attempts: {state.attempts} | Complete: {state.completed} | Incomplete: {state.incomplete}")
    PyImGui.text(f"Deaths: {state.deaths} | Scrolls consumed: {state.scrolls_used}")
    PyImGui.separator()
    PyImGui.text(f"XP earned: {state.xp:,} | Skill points earned: {state.skill_points}")
    elapsed = state.elapsed_seconds + (max(0.0, _now() - state.session_started) if state.active else 0.0)
    if elapsed > 10:
        PyImGui.text(f"XP/hour: {state.xp * 3600 / elapsed:,.0f} | Skill points/hour: {state.skill_points * 3600 / elapsed:.1f}")
    PyImGui.text(f"Last run: {state.last_xp:,} XP | {state.last_skill_points} points | {state.last_seconds:.1f}s")
    PyImGui.text(f"Best successful run: {state.best_seconds:.1f}s")
    PyImGui.text(f"Kills: {state.last_kills} | Peak pack: {state.peak_pack} | Boss dead: {state.boss_cleared}")
    PyImGui.text(f"Hero distance: {state.hero_distance:.0f}u | EoE distance: {state.spirit_distance:.0f}u")
    if state.last_failure:
        PyImGui.text_wrapped(f"Last issue: {state.last_failure}")
    if state.stop_reason:
        PyImGui.text_wrapped(f"Stopped: {state.stop_reason}")
    PyImGui.text_wrapped("XP and earned points are read from the character, not estimated from kills. Counters reset on widget reload.")


def _on_stopped() -> None:
    if state.active:
        if botting_tree is not None:
            # Stop has already restored isolation/widgets; only reset local policy
            # for the next start, without reapplying account isolation.
            botting_tree.headless_heroai_enabled = False
            botting_tree.DisableLooting()
        if state.run_started:
            state.clear_ok = False
            state.last_failure = state.last_failure or "Session interrupted."
            _finish_attempt()
        state.elapsed_seconds += max(0.0, _now() - state.session_started)
        state.active = False
        state.recovery_requested = False
        state.step = "Idle"


def on_disable() -> None:
    if botting_tree is not None:
        if botting_tree.IsStarted():
            botting_tree.Stop()
        else:
            botting_tree.Reset()
    _on_stopped()


def tooltip() -> None:
    PyImGui.begin_tooltip()
    PyImGui.text("Raptor Farm BT - experimental R/W Hard Mode XP farm")
    PyImGui.text("One R/P hero casts EoE then retreats. Optional XP scroll and loot.")
    PyImGui.end_tooltip()


def main() -> None:
    global settings, scroll_choice, loot_enabled
    if settings is None:
        settings = Settings(INI_PATH, "account")
        scroll_choice = max(0, min(len(SCROLLS) - 1, settings.get_int("Farm", "scroll", 0)))
        loot_enabled = settings.get_bool("Farm", "loot", True)
    tree = ensure_botting_tree()
    if tree.IsStarted() and not tree.IsPaused() and Map.IsMapReady() and Party.IsPartyLoaded():
        if not state.active:
            _start_session()
        try:
            _sample_progress()
            health_ready = True
            if state.run_started and _field() and state.step != RETURN_STEP:
                state.last_kills = max(state.last_kills, int(Map.GetFoesKilled()))
                health = _poll_player_health()
                health_ready = health == "alive"
                if health == "dead":
                    state.deaths += 1
                    _fail(f"Confirmed player death during {state.step}: {state.last_health_detail}.", recover=True)
                elif health == "unavailable":
                    _fail(f"Player data unavailable during {state.step} (not counted as death): {state.last_health_detail}.", recover=True)
                elif health_ready and not _party_ok():
                    _fail("Dedicated farm party changed; stop for safety.", recover=False)
            else:
                _reset_health_monitor()
            if health_ready and not state.recovery_requested and not state.stop_reason:
                tree.tick()
            if state.recovery_requested:
                _farm_ai_off()
                state.recovery_requested = False
                _reset_health_monitor()
                # Reset only the planner/runtime while already started. Do not
                # capture a second account-isolation/widget restore snapshot.
                if not tree.RestartFromNamedPlannerStep(RETURN_STEP, auto_start=False):
                    state.stop_reason = "Recovery step unavailable. Return to Rata Sum manually."
                else:
                    state.step = RETURN_STEP
        except Exception as exc:
            state.stop_reason = f"{state.step}: {type(exc).__name__}: {exc}"
            _log(traceback.format_exc(), True)
    if state.stop_reason and tree.IsStarted():
        _log(state.stop_reason, True)
        tree.Stop()
    if not tree.IsStarted():
        _on_stopped()
    icon = os.path.join(PySystem.Console.get_projects_path(), MODULE_ICON)
    tree.UI.draw_window(icon_path=icon, iconwidth=96, main_child_dimensions=(550, 380),
                        extra_tabs=[("Config", _draw_config), ("Statistics", _draw_stats)])


if __name__ == "__main__":
    main()
