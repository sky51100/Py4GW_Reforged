from __future__ import annotations

import math
import os
import time
import traceback
from collections.abc import Callable
from functools import partial

import PyImGui
import PySystem

from Py4GWCoreLib import (
    ActionQueueManager, Agent, AgentArray, ConsoleLog, GLOBAL_CACHE, Map, Party, Player, Routines,
)
from Py4GWCoreLib.BottingTree import BottingTree
from Py4GWCoreLib.botting_tree_src.account_config import BottingTreeAccountConfig
from Py4GWCoreLib.Skillbar import SkillBar
from Py4GWCoreLib.enums import Range
from Py4GWCoreLib.enums_src.Model_enums import ModelID
from Py4GWCoreLib.enums_src.Hero_enums import HeroType
from Py4GWCoreLib.py4gwcorelib_src.BehaviorTree import BehaviorTree
from Py4GWCoreLib.py4gwcorelib_src.Settings import Settings
from Py4GWCoreLib.py4gwcorelib_src.Utils import Utils
from Py4GWCoreLib.py4gwcorelib_src.system_settings.loot_filters.controller import LootFilters
from Py4GWCoreLib.routines_src.BehaviourTrees import BT as RoutinesBT
from Sources.ApoSource.ApoBottingLib import wrappers as BT

MODULE_NAME = "Raptor Farm Warrior BT"
MODULE_CATEGORY = "Automation"
MODULE_TAGS = ["Farm", "Raptor", "BT", "Hard Mode"]
MODULE_DESCRIPTION = "W/N HM Raptor farm: adaptive AutoIt pull, MoP and Whirlwind retries; exact P/Rt hero."
MODULE_ICON = "Assets\\Textures\\Module_Icons\\raptor.png"
INI_PATH = "Widgets/Automation/Bots/Farmers/Raptor_Farm_Warrior_BT.ini"

RATA_SUM = 640
RIVEN_EARTH = 501
# W/N and P/Rt templates from the Rattiev / Night / Gahais AutoIt farm.
PLAYER_TEMPLATE = "OQQUc4oQt6SWC0kqM5F9Fja7grFA"
PLAYER_ATTRIBUTES = {7: 12, 17: 2, 20: 6, 21: 11}
MARK_OF_PAIN, IAU, PROTECTORS_DEFENSE, WARY_STANCE = 150, 2356, 810, 377
HUNDRED_BLADES, SOLDIERS_DEFENSE, WHIRLWIND_ATTACK, SHIELD_BASH = 381, 1699, 2107, 363
PLAYER_SKILLS = (MARK_OF_PAIN, IAU, PROTECTORS_DEFENSE, WARY_STANCE,
                 HUNDRED_BLADES, SOLDIERS_DEFENSE, WHIRLWIND_ATTACK, SHIELD_BASH)
SKILL_NAMES = ("Mark of Pain", "I Am Unstoppable!", "Protector's Defense", "Wary Stance",
               "Hundred Blades", "Soldier's Defense", "Whirlwind Attack", "Shield Bash")
HERO_TEMPLATE = "OQijEqmMKODbe8O2Efjrx0bWMA"
HERO_ATTRIBUTES = {33: 10, 38: 12, 40: 8}
VOCAL_WAS_SOGOLON, INCOMING, FALL_BACK, ENDURING_HARMONY = 1731, 1596, 1595, 1574
MAKE_HASTE, STAND_YOUR_GROUND, CANT_TOUCH_THIS, BLADETURN_REFRAIN = 1591, 1589, 1780, 1580
HERO_SKILLS = (VOCAL_WAS_SOGOLON, INCOMING, FALL_BACK, ENDURING_HARMONY,
               MAKE_HASTE, STAND_YOUR_GROUND, CANT_TOUCH_THIS, BLADETURN_REFRAIN)
DEFAULT_HERO_ID = int(HeroType.GeneralMorgahn.value)
PARAGON_HERO_IDS = frozenset((DEFAULT_HERO_ID, int(HeroType.Hayda.value),
                              int(HeroType.KeiranThackeray.value)))
HERO_JOIN_TIMEOUT = 12.0
HERO_BUILD_TIMEOUT = 8.0
LOOT_APPEARANCE_GRACE = 3.0
LOOT_STABLE_CLEAR = 1.5
LOOT_TIMEOUT = 60.0
SAURIAN_BONE = int(ModelID.Saurian_Bone.value)
RECOVERY_RETURN_TIMEOUT_MS = 18000

OUTPOST_APPROACH = (19700.0, 16800.0)
OUTPOST_EXIT = (20084.0, 16854.0)
ASURA_TITLE_ID = 38
ASURA_TITLE_MAX = 160000
BLESSING_REFERENCE = (-20000.0, 3000.0)
BLESSING_NPC_MODELS = frozenset((6755, 6756, 6775, 6779))
ASURAN_BLESSING_EFFECTS = (2434, 2435, 2436, 2481, 2548, 2552, 2553, 2554, 2555)
CAVE_APPROACH = (-22015.0, -7502.0)
CAVE_ENTRY = (-21333.0, -8384.0)
BEFORE_PULL = (-20930.0, -9480.0)
FIRST_MARK_POINT = (-20695.0, -9900.0)
FIRST_MARK_REFERENCE = (-20042.0, -10251.0)
HERO_RETREAT = (-25309.0, -4212.0)
PULL_ROUTE = [(-20000.0, -10300.0), (-19500.0, -11500.0),
              (-20500.0, -12000.0), (-21000.0, -12200.0),
              (-21500.0, -12000.0), (-22000.0, -12000.0)]
BOSS_SEARCH_ROUTE = [(-22300.0, -12000.0), (-22600.0, -12000.0)]
SPIKE_BOSS_AGGROED = (-22400.0, -12400.0)
SPIKE_BOSS_NOT_AGGROED = (-23300.0, -12050.0)
RAPTOR_NESTLING_MODEL = 6362  # Observed in the Riven Earth runtime log.
SPIKE_SURVIVORS = 10
SUCCESS_SURVIVORS = 4
MAX_CONSECUTIVE_FAILURES = 3


DEATH_CONFIRM_SECONDS = 1.25
PLAYER_DATA_TIMEOUT = 6.0
RETURN_STEP = "Return to Rata Sum"
NS = BehaviorTree.NodeState

# Shared options only; every waypoint is a native movement tree.
FARM_MOVE = partial(
    RoutinesBT.Movement.Move, timeout_ms=15000, pause_on_combat=False,
    pause_on_combat_stance=False, allow_waypoint_jitter=False,
    allow_strafe_recovery=True,
)


class FarmState:
    # Py4GW executes scripts without necessarily registering a module in sys.modules.
    # Avoid dataclasses reflection on postponed annotations in this loader.
    def __init__(self) -> None:
        self.active: bool = False
        self.step: str = "Idle"
        self.run_started: float = 0.0
        self.attempts: int = 0
        self.completed: int = 0
        self.incomplete: int = 0
        self.deaths: int = 0
        self.consecutive_failures: int = 0
        self.last_seconds: float = 0.0
        self.last_kills: int = 0
        self.best_seconds: float = 0.0
        self.first_mark_target: int = 0
        self.mark_target: int = 0
        self.peak_pack: int = 0
        self.boss_agent: int = 0
        self.boss_cleared: bool = False
        self.clear_ok: bool = False
        self.recovery_requested: bool = False
        self.recovery_tree: BehaviorTree | None = None
        self.stop_reason: str = ""
        self.last_failure: str = ""
        self.session_loot: bool = True
        self.session_bones: bool = True
        self.added_bones: bool = False
        self.templates_loaded: bool = False
        self.loot_defense_next: float = 0.0
        self.spike_attempts: int = 0
        self.survivors: int = 0
        self.health_pending_since: float = 0.0
        self.health_pending_kind: str = ""
        self.last_health_detail: str = ""


state = FarmState()
botting_tree: BottingTree | None = None
settings: Settings | None = None
loot_enabled = True
loot_saurian_bones = True


def _log(message: str, warning: bool = False) -> None:
    ConsoleLog(MODULE_NAME, message, PySystem.Console.MessageType.Warning if warning else PySystem.Console.MessageType.Info)


def _hero_roster_ids() -> tuple[int, ...]:
    ids: list[int] = []
    for hero in Party.GetHeroes() or []:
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
    heroes = Party.GetHeroes() or []
    return int(getattr(heroes[0], "agent_id", 0) or 0) if len(heroes) == 1 else 0


def _hero_bar() -> tuple[int, ...]:
    return tuple(int(getattr(getattr(skill, "id", None), "id", 0) or 0)
                 for skill in (SkillBar.GetHeroSkillbar(1) or []))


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
    if dead_flag and dead_map:
        return "dead", detail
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
    now = time.monotonic()
    state.last_health_detail = detail
    if kind == "dead":
        # Zero HP plus both independent native death indicators is conclusive.
        # A single flag still uses the debounce below.
        return "dead"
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


def _start_session() -> None:
    state.active = True
    state.session_loot = loot_enabled
    state.session_bones = loot_saurian_bones
    state.added_bones = False
    state.recovery_tree = None
    state.templates_loaded = False
    _reset_health_monitor()
    state.stop_reason = ""
    state.recovery_requested = False
    state.consecutive_failures = 0
    _log("Session started. Solo account; native hero micro only.")


def _start_attempt() -> NS:
    state.run_started = time.monotonic()
    _reset_health_monitor()
    state.attempts += 1
    state.last_kills = 0
    state.first_mark_target = state.mark_target = 0
    state.peak_pack = 0
    state.spike_attempts = 0
    state.survivors = 0
    state.loot_defense_next = 0.0
    state.boss_agent = 0
    state.boss_cleared = False
    state.clear_ok = False
    state.recovery_requested = False
    state.last_failure = ""
    return NS.SUCCESS


def _finish_attempt() -> NS:
    if not state.run_started:
        return NS.SUCCESS
    state.last_seconds = time.monotonic() - state.run_started
    if state.clear_ok:
        state.completed += 1
        state.consecutive_failures = 0
        if not state.best_seconds or state.last_seconds < state.best_seconds:
            state.best_seconds = state.last_seconds
    else:
        state.incomplete += 1
        state.consecutive_failures += 1
    _log(f"Run {state.attempts}: {'complete' if state.clear_ok else 'incomplete'}, "
         f"kills={state.last_kills}, "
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
            self._started = time.monotonic()
        self._child.root.blackboard = self.blackboard
        self._child.blackboard = self.blackboard
        result = self._child.tick()
        if result == NS.FAILURE or (result == NS.RUNNING and time.monotonic() - self._started > self._timeout):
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


# Party, build and run preparation

def _validate_player(*, in_outpost: bool = False) -> NS:
    # Never teleport or rebuild a team containing other real players.
    if not Party.IsPartyLeader() or Party.GetPlayerCount() != 1:
        _fail("Start on your Warrior as solo party leader (no other human players). Party not modified.", recover=False)
        return NS.FAILURE
    if Agent.GetProfessionIDs(Player.GetAgentID())[0] != 1 or Agent.GetLevel(Player.GetAgentID()) != 20:
        _fail("This W/N farm requires a level-20 primary Warrior.", recover=False)
        return NS.FAILURE
    if in_outpost and (not Map.IsOutpost() or Map.GetMapID() != RATA_SUM):
        _fail("Party setup is only allowed in Rata Sum.", recover=False)
        return NS.FAILURE
    if in_outpost and not Party.IsHardModeUnlocked():
        _fail("Hard Mode is not unlocked.", recover=False)
        return NS.FAILURE
    if state.session_loot and GLOBAL_CACHE.Inventory.GetFreeSlotCount() < 3:
        _fail("Fewer than 3 free inventory slots. Empty your bags and restart.", recover=False)
        return NS.FAILURE
    return NS.SUCCESS


def _paragon_hero_ready() -> bool:
    # Validate roster membership, not the explorable-only living-agent data.
    if not _party_ok():
        return False
    ids = _hero_roster_ids()
    if len(ids) != 1:
        return False
    if ids[0] in PARAGON_HERO_IDS:
        return True
    aid = _hero_id()
    return bool(aid and Agent.GetProfessionIDs(aid)[0] == 9)


def _wait_for_paragon_party() -> BehaviorTree:
    started = 0.0
    last_snapshot: tuple | None = None

    def tick() -> NS:
        nonlocal started, last_snapshot
        now = time.monotonic()
        started = started or now
        snapshot = (Party.GetPlayerCount(), Party.GetHeroCount(),
                    Party.GetHenchmanCount(), _hero_roster_ids())
        if _paragon_hero_ready():
            _log(f"Paragon hero ready: roster={snapshot[3]}; loading hero template next.")
            return NS.SUCCESS
        if snapshot != last_snapshot:
            _log(f"Waiting for hero: players={snapshot[0]}, heroes={snapshot[1]}, "
                 f"henchmen={snapshot[2]}, hero IDs={snapshot[3]}.")
            last_snapshot = snapshot
        if now - started >= HERO_JOIN_TIMEOUT:
            _fail(f"Paragon hero did not join. Party={snapshot}. Make sure General Morgahn is unlocked.", recover=False)
            return NS.FAILURE
        return NS.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name="Wait for Paragon hero party record", action_fn=tick))


def _player_template_ok() -> bool:
    return (
        tuple(SkillBar.GetSkillbar()) == PLAYER_SKILLS
        and Agent.GetProfessionIDs(Player.GetAgentID()) == (1, 4)
        and Agent.GetAttributesDict(Player.GetAgentID()) == PLAYER_ATTRIBUTES
    )


def _wait_for_hero_build() -> BehaviorTree:
    started = 0.0

    def tick() -> NS:
        nonlocal started
        now = time.monotonic()
        started = started or now
        bar = _hero_bar()
        if bar == HERO_SKILLS:
            _log("Hero P/Rt skillbar verified.")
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

    return BehaviorTree(BehaviorTree.ActionNode(name="Verify loaded P/Rt skillbar", action_fn=tick))


def _verify_field_hero() -> BehaviorTree:
    started = 0.0

    def tick() -> NS:
        nonlocal started
        now = time.monotonic()
        started = started or now
        aid = _hero_id()
        bar = _hero_bar()
        if _paragon_hero_ready() and aid and Agent.IsValid(aid) and bar == HERO_SKILLS:
            prof = Agent.GetProfessionIDs(aid)
            attrs = Agent.GetAttributesDict(aid)
            if prof == (9, 8) and (not attrs or attrs == HERO_ATTRIBUTES):
                if not attrs:
                    _log("Hero base attributes unavailable; the P/Rt skillbar is correct. Verify Restoration, Command and Leadership manually.", True)
                else:
                    _log(f"Hero P/Rt template and base attributes verified: {attrs}.")
                return NS.SUCCESS
        if now - started >= HERO_BUILD_TIMEOUT:
            state.last_failure = (f"Field hero verification failed: agent={aid}, roster={_hero_roster_ids()}, "
                                  f"skills={bar}, expected={HERO_SKILLS}.")
            _log(state.last_failure, True)
            return NS.FAILURE
        return NS.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name="Verify hero in explorable map", action_fn=tick))


def _load_player_build() -> BehaviorTree:
    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        if state.templates_loaded and _player_template_ok():
            return BT.Succeeder("Player template already correct")
        return BT.Sequence("Load W/N skills and attributes", children=[
            BT.LoadSkillbar(PLAYER_TEMPLATE, log=True), BT.Wait(700),
            BehaviorTree.WaitUntilNode(
                name="Confirm W/N profession, skills and base attributes", throttle_interval_ms=0,
                condition_fn=lambda: NS.SUCCESS if _player_template_ok() else NS.RUNNING,
            ),
        ])
    return BT.Subtree("Set player template", choose)


def _setup_party() -> BehaviorTree:
    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        if _validate_player(in_outpost=True) != NS.SUCCESS:
            return BT.Failer("Party setup blocked")
        if _paragon_hero_ready():
            return _wait_for_paragon_party()
        state.templates_loaded = False
        _log("Building dedicated farm party: player + General Morgahn.")
        # Do not leave an already-empty party. Use the same native LoadParty
        # operation as CreateParty, but without an unnecessary LeaveParty.
        if Party.GetHeroCount() == 0 and Party.GetHenchmanCount() == 0:
            create = RoutinesBT.Party.LoadParty(hero_ids=[DEFAULT_HERO_ID], henchman_ids=[], log=True)
        else:
            create = BT.CreateParty(hero_ids=[DEFAULT_HERO_ID], henchman_ids=[], multibox_invite=False, log=True)
        return BT.Sequence("Create solo P/Rt hero party", children=[
            create, BT.Wait(500), _wait_for_paragon_party(),
        ])
    return BT.Subtree("Set up Paragon hero party", choose)


def _load_hero_build() -> BehaviorTree:
    def mark_loaded() -> NS:
        state.templates_loaded = True
        return NS.SUCCESS

    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        children: list[BehaviorTree | BehaviorTree.Node] = []
        if not state.templates_loaded or _hero_bar() != HERO_SKILLS:
            _log(f"Loading P/Rt hero template into hero slot 1: {HERO_TEMPLATE}")
            children.extend([BT.LoadHeroSkillbar(1, HERO_TEMPLATE, log=True), BT.Wait(700)])
        children.extend([
            _wait_for_hero_build(),
            BehaviorTree.ActionNode(name="Mark templates loaded", action_fn=mark_loaded),
        ])
        return BT.Sequence("Load and verify P/Rt skills and attributes", children=children)
    return BT.Subtree("Set hero template", choose)


def _lock_outpost_hero() -> NS:
    hid = _hero_id()
    if not _paragon_hero_ready():
        state.last_failure = "Paragon hero is missing from party."
        return NS.FAILURE
    if not hid:
        _log("Hero agent not yet available in outpost; applying skill locks upon map entry.", True)
        return NS.SUCCESS
    # Queue all eight slots even when the skillbar is not readable in town.
    for slot in range(1, 9):
        GLOBAL_CACHE.Party.Heroes.SetSkillAIEnabled(hid, slot, False)
    GLOBAL_CACHE.Party.Heroes.SetHeroBehavior(hid, 2)
    _unflag_local_heroes()
    _log(f"Hero native skill AI disabled; avoid mode (agent={hid}).")
    return NS.SUCCESS


def _unflag_local_heroes() -> NS:
    GLOBAL_CACHE.Party.Heroes.UnflagAllHeroes()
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


def _asura_blessing() -> BehaviorTree:
    def active() -> bool:
        pid = Player.GetAgentID()
        return any(GLOBAL_CACHE.Effects.HasEffect(pid, effect) for effect in ASURAN_BLESSING_EFFECTS)

    def report() -> NS:
        _log("Asura blessing confirmed." if active() else
             "Asura blessing not detected; continuing the farm.", not active())
        return NS.SUCCESS

    def skip() -> NS:
        _log("Asura blessing NPC interaction failed; continuing without blessing.", True)
        return NS.SUCCESS

    def choose(_node: BehaviorTree.Node) -> BehaviorTree:
        data = Player.GetTitle(ASURA_TITLE_ID)
        if data is not None and int(data.current_points) >= ASURA_TITLE_MAX:
            return BT.Succeeder("Asura title already maxed")
        if active():
            return BT.Succeeder("Already blessed")
        candidates = [aid for aid in AgentArray.GetNPCMinipetArray()
                      if Agent.IsValid(aid) and Agent.IsNPC(aid)
                      and int(Agent.GetModelID(aid) or 0) in BLESSING_NPC_MODELS]
        if not candidates:
            return BehaviorTree(BehaviorTree.ActionNode(name="Blessing NPC not visible", action_fn=skip))
        npc = min(candidates, key=lambda a: math.dist(Agent.GetXY(a), BLESSING_REFERENCE))
        pos = Agent.GetXY(npc)
        _log(f"Request Asura blessing from NPC {npc}, position={pos}.")
        return BT.Selector(name="Asura blessing or skip safely", children=[
            BT.Sequence("Visit Asura blessing NPC", children=[
                BT.MoveAndDialog(pos, dialog_id=0x84, target_distance=250.0,
                                 move_tolerance=120.0, pause_on_combat=False, log=True),
                BT.Wait(1000), BehaviorTree.ActionNode(name="Report Asura blessing", action_fn=report),
            ]),
            BehaviorTree.ActionNode(name="Continue after optional blessing failure", action_fn=skip),
        ])
    return BT.Subtree("AutoIt Asura blessing if title not maxed", choose)


def _prepare() -> BehaviorTree:
    return BT.Sequence("Prepare Rata Sum", children=[
        BehaviorTree.ActionNode(name="Validate solo player before travel", action_fn=lambda: _validate_player()),
        ensure_botting_tree().Config.Pacifist(
            account_isolation=True, multi_account=False, auto_loot=False,
            resurrection_scroll=False, pause_on_danger=False,
        ),
        BT.Travel(target_map_id=RATA_SUM, log=True), BT.WaitForMapLoad(RATA_SUM),
        BehaviorTree.ActionNode(name="Validate solo player in Rata Sum", action_fn=lambda: _validate_player(in_outpost=True)),
        _load_player_build(),
        _setup_party(),
        _load_hero_build(),
        BehaviorTree.ActionNode(name="Disable hero autonomous skill usage", action_fn=_lock_outpost_hero),
        BT.Wait(700),
        BT.SetHardMode(True, log=True),
        BehaviorTree.WaitUntilNode(
            name="Confirm Hard Mode", throttle_interval_ms=0,
            condition_fn=lambda: NS.SUCCESS if Party.IsHardMode() else NS.RUNNING,
        ),
        BT.Selector(name="Set Asura title if needed", children=[
            BehaviorTree.ConditionNode(name="Asura title active", condition_fn=lambda: Player.GetActiveTitleID() == ASURA_TITLE_ID),
            RoutinesBT.Party.SetTitle(ASURA_TITLE_ID, log=True, aftercast_ms=0),
        ]),
        BehaviorTree.ActionNode(name="Begin attempt", action_fn=_start_attempt),
    ])


# Combat targeting, native skill dispatch and confirmed casts

def _hero_cast(slot: int, target_player: bool = False) -> BehaviorTree:
    # Each hero cast has a short bounded confirmation. A failed support cast is
    # logged rather than silently assumed, so movement/rotation can be compared.
    sent = 0.0
    def tick() -> NS:
        nonlocal sent
        now = time.monotonic()
        hid = _hero_id()
        bar = SkillBar.GetHeroSkillbar(1) or []
        if not hid or Agent.IsDead(hid) or len(bar) < slot:
            state.last_failure = f"Hero unavailable for slot {slot}."
            return NS.FAILURE
        skill = bar[slot - 1]
        skill_id = int(getattr(getattr(skill, "id", None), "id", 0) or 0)
        if skill_id != HERO_SKILLS[slot - 1] or not skill_id:
            state.last_failure = f"Unexpected hero skill in slot {slot}: {skill_id}."
            return NS.FAILURE
        recharge = getattr(skill, "recharge", None)
        if not sent:
            if recharge is not None and recharge > 0:
                _log(f"Hero slot {slot} already recharging; continuing.", True)
                return NS.SUCCESS
            SkillBar.HeroUseSkill(Player.GetAgentID() if target_player else 0, slot, 1)
            sent = now
            _log(f"Hero slot {slot} requested: skill={skill_id}, target_player={target_player}.")
            return NS.RUNNING
        if recharge is not None and recharge > 0:
            _log(f"Hero slot {slot} confirmed by recharge.")
            return NS.SUCCESS
        # Enduring Harmony and Bladeturn Refrain have 1s activation,
        # so the previous sub-second confirmation deadline could flag the
        # hero away before its cast was complete.
        if now - sent >= (3.0 if slot in (1, 4, 8) else 0.9):
            _log(f"Hero slot {slot}: no recharge confirmation; inspect support/energy in game.", True)
            return NS.SUCCESS
        return NS.RUNNING
    return BehaviorTree(BehaviorTree.ActionNode(name=f"Hero slot {slot}", action_fn=tick))


def _foes(radius: float = Range.Spellcast.value) -> list[int]:
    return [aid for aid in Routines.Agents.GetFilteredEnemyArray(*Player.GetXY(), radius)
            if Agent.IsValid(aid)]


def _raptors(radius: float = Range.Spellcast.value) -> list[int]:
    # NPC profession metadata can be zero in this client. Use the observed
    # nestling model and the source's boss flag instead of profession alone.
    return [aid for aid in _foes(radius)
            if (Agent.GetModelID(aid) == RAPTOR_NESTLING_MODEL and Agent.GetLevel(aid) == 25)
            or (Agent.GetLevel(aid) == 30 and Agent.HasBossGlow(aid))
            or (Agent.GetProfessionIDs(aid)[0] == 7 and Agent.GetLevel(aid) in (25, 30))]


def _boss(foes: list[int]) -> int:
    return next((aid for aid in foes if Agent.HasBossGlow(aid) and Agent.GetLevel(aid) == 30), 0)


def _boss_in_compass() -> int:
    return _boss(_foes(Range.Compass.value))


def _boss_aggroed() -> bool:
    aid = _boss_in_compass()
    return bool(aid and (Agent.IsInCombatStance(aid) or Agent.IsAttacking(aid)
                         or Agent.IsCasting(aid)))


def _first_mark_target() -> int:
    # Match the AutoIt coordinate-based targeting. Prefer the normal HM
    # nestling signature, but do not depend on profession/level metadata
    # being populated on every tick. Restrict fallback to hostiles around
    # the cave reference and in the player's spell range.
    nearby = [aid for aid in _foes()
              if math.dist(Agent.GetXY(aid), FIRST_MARK_REFERENCE) <= 1500.0]
    nestlings = [aid for aid in nearby if Agent.GetLevel(aid) == 25
                 and (Agent.GetModelID(aid) == RAPTOR_NESTLING_MODEL
                      or Agent.GetProfessionIDs(aid)[0] == 7)]
    lv25 = [aid for aid in nearby if Agent.GetLevel(aid) == 25]
    return Utils.GetFirstFromArray(AgentArray.Sort.ByDistance(nestlings or lv25 or nearby, FIRST_MARK_REFERENCE))


def _second_mark_target() -> int:
    # Prefer an unhexed Raptor near Rekoff when the boss is in spell range.
    # Otherwise use the nearest to the player. Re-evaluate at actual cast time.
    foes = _raptors() or _foes()
    boss = _boss(foes)
    origin = Agent.GetXY(boss) if boss else Player.GetXY()
    # Do not mark the boss itself when an unhexed nestling can damage it.
    nestlings = [aid for aid in foes if Agent.GetLevel(aid) == 25 and not Agent.IsHexed(aid)]
    unhexed = [aid for aid in foes if not Agent.IsHexed(aid)]
    return Utils.GetFirstFromArray(AgentArray.Sort.ByDistance(nestlings or unhexed or foes, origin))


def _whirlwind_target() -> int:
    # A distant target would make the player move and cancel Protector's Defense.
    return Utils.GetFirstFromArray(AgentArray.Sort.ByDistance(
        _raptors(Range.Adjacent.value) or _foes(Range.Adjacent.value), Player.GetXY()))


def _ready(slot: int) -> bool:
    skill = PLAYER_SKILLS[slot - 1]
    return (SkillBar.GetSkillIDBySlot(slot) == skill
            and Routines.Checks.Skills.IsSkillIDReady(skill)
            and Routines.Checks.Skills.HasEnoughEnergy(Player.GetAgentID(), skill)
            and Routines.Checks.Skills.HasEnoughAdrenalineBySlot(slot))


def _can_send() -> bool:
    return (Routines.Checks.Skills.CanCast()
            and ActionQueueManager().IsEmpty("ACTION"))


def _player_cast(slot: int, target_fn: Callable[[], int] | None = None,
                 *, timeout: float = 3.0, mark: str = "", optional: bool = False) -> BehaviorTree:
    """Bounded, tick-driven native cast. Retry only when still recharged."""
    started: float | None = None
    sent: float | None = None
    target = 0
    was_hexed = False
    attempts = 0
    best_detail = ""

    def fail_or_skip(detail: str) -> NS:
        if optional:
            _log(detail + " Continuing (optional skill).", True)
            return NS.SUCCESS
        state.last_failure = detail
        return NS.FAILURE

    def tick() -> NS:
        nonlocal started, sent, target, was_hexed, attempts, best_detail
        now = time.monotonic()
        if started is None:
            started = now
        skill = PLAYER_SKILLS[slot - 1]
        name = SKILL_NAMES[slot - 1]
        if sent is not None:
            data = GLOBAL_CACHE.SkillBar.GetSkillData(slot)
            recharge = int(getattr(data, "recharge", 0) or 0)
            hexed = bool(target and Agent.IsValid(target) and Agent.IsHexed(target)) if slot == 1 else False
            if recharge > 0 or (slot == 1 and hexed and not was_hexed):
                if mark:
                    setattr(state, mark, target)
                if slot == 1 and not hexed:
                    _log(f"Mark of Pain went on recharge (target={target}); hex not yet visible, as in AutoIt recharge-based confirmation.", True)
                else:
                    _log(f"Player slot {slot} {name} confirmed after {now - sent:.2f}s (target={target}).")
                return NS.SUCCESS
            if now - sent < (2.0 if slot == 1 else 0.75):
                return NS.RUNNING
            if attempts >= (4 if slot == 1 else 2) or now - started >= timeout:
                return fail_or_skip(f"Slot {slot} {name}: cast not confirmed after {attempts} request(s), target={target}.")
            _log(f"Slot {slot} {name}: still recharged, retrying.", True)
            sent = None
        if now - started >= timeout:
            return fail_or_skip(f"Slot {slot} {name}: not ready after {timeout:.1f}s ({best_detail}).")
        if not _ready(slot):
            best_detail = "recharge, energy or adrenaline"
            if optional:
                return fail_or_skip(f"Slot {slot} {name}: not currently ready.")
            return NS.RUNNING
        if not _can_send():
            best_detail = "casting, knockdown or queued action"
            return NS.RUNNING
        target = int(target_fn() or 0) if target_fn else 0
        if target_fn and (not target or not Agent.IsValid(target) or Agent.IsDead(target)):
            best_detail = "no eligible target"
            if mark == "first_mark_target":
                best_detail += f" at {Player.GetXY()}"
            return NS.RUNNING
        was_hexed = bool(slot == 1 and Agent.IsHexed(target))
        if target_fn:
            SkillBar.UseSkill(slot, target)
        else:
            SkillBar.UseSkillTargetless(slot)
        sent = now
        attempts += 1
        _log(f"Player slot {slot} {name} requested: target={target}, hp={Agent.GetHealth(Player.GetAgentID()):.0%}, foes={len(_raptors())}.")
        return NS.RUNNING

    return BehaviorTree(BehaviorTree.ActionNode(name=f"Slot {slot}: {SKILL_NAMES[slot - 1]}", action_fn=tick))


# Farm route and W/N rotation

def _approach() -> BehaviorTree:
    # The first move is deliberately asynchronous: run buffs after 7 seconds,
    # rather than waiting for arrival at the cave approach point.
    def start_move() -> NS:
        Player.Move(*CAVE_APPROACH)
        return NS.SUCCESS

    return BT.Sequence("AutoIt approach and P/Rt support", children=[
        BehaviorTree.ActionNode(name="Start cave approach", action_fn=start_move), BT.Wait(7000),
        _hero_cast(3), BT.Wait(500),
        _player_cast(2, timeout=1.5, optional=True),
        FARM_MOVE(*CAVE_ENTRY, tolerance=120.0, avoid_obstacles=False),
        _hero_cast(4, True), BT.Wait(1800),
        _hero_cast(5, True), BT.Wait(50),
        _hero_cast(6), BT.Wait(50),
        _hero_cast(7), BT.Wait(50),
        _hero_cast(8, True),
        # Flag the hero away before walking into the raptors; unlike a
        # raw Move command this BT point waits for confirmed arrival.
        RoutinesBT.Party.FlagHero(1, *HERO_RETREAT, log=True), BT.Wait(250),
        FARM_MOVE(*BEFORE_PULL, tolerance=100.0, avoid_obstacles=False),
    ])


def _first_mark() -> BehaviorTree:
    return BT.Sequence("Start pull: Shield Bash > Mark of Pain", children=[
        FARM_MOVE(*FIRST_MARK_POINT, tolerance=100.0, avoid_obstacles=True),
        _player_cast(8, optional=True, timeout=2.0),
        _player_cast(1, _first_mark_target, timeout=10.0, mark="first_mark_target"),
        BT.Wait(250),
    ])


def _pull() -> BehaviorTree:
    def check_point(point: tuple[float, float]) -> BehaviorTree:
        def choose(_node: BehaviorTree.Node) -> BehaviorTree:
            if _boss_aggroed():
                _log(f"Rekoff already aggroed; skip optional waypoint {point}.")
                return BT.Succeeder("Rekoff already aggroed")
            _log(f"Rekoff not aggroed; move to search waypoint {point}.")
            return FARM_MOVE(*point, tolerance=120.0, avoid_obstacles=True)
        return BT.Subtree("Conditional boss search waypoint", choose)

    def spike_point(_node: BehaviorTree.Node) -> BehaviorTree:
        has_boss = _boss_aggroed()
        dest = SPIKE_BOSS_AGGROED if has_boss else SPIKE_BOSS_NOT_AGGROED
        _log(f"Rekoff aggro={has_boss}; choose spike point {dest}.")
        return FARM_MOVE(*dest, tolerance=45.0, avoid_obstacles=True)

    return BT.Sequence("AutoIt pull with body-block avoidance", children=[
        *[FARM_MOVE(*point, tolerance=120.0, avoid_obstacles=True) for point in PULL_ROUTE],
        *[check_point(point) for point in BOSS_SEARCH_ROUTE],
        BT.Subtree("Choose final point by Rekoff aggro", spike_point),
    ])


def _pack_and_mark_wait() -> BehaviorTree:
    started: float | None = None
    next_log = next_unstuck = 0.0

    def tick() -> NS:
        nonlocal started, next_log, next_unstuck
        now = time.monotonic()
        if started is None:
            started = now
            next_unstuck = now + 2.75
        earshot = len(_foes(Range.Earshot.value))
        area = len(_foes(Range.Area.value))
        recharged = Routines.Checks.Skills.IsSkillIDReady(MARK_OF_PAIN)
        ball = earshot > 0 and area >= earshot - 2
        hp = Agent.GetHealth(Player.GetAgentID())
        first = state.first_mark_target
        first_hex_in_ball = (first > 0 and Agent.IsValid(first) and not Agent.IsDead(first)
                             and Agent.IsHexed(first)
                             and math.dist(Agent.GetXY(first), Player.GetXY()) <= Range.Area.value)
        if now >= next_log:
            recharge = getattr(GLOBAL_CACHE.SkillBar.GetSkillData(1), "recharge", 0)
            adrenaline = getattr(GLOBAL_CACHE.SkillBar.GetSkillData(7), "adrenaline_a", 0)
            _log(f"Waiting for MoP and ball: area={area}, earshot={earshot}, recharged={recharged}, "
                 f"recharge_raw={recharge}, first_hex_in_ball={first_hex_in_ball}, "
                 f"hp={hp:.0%}, Whirlwind adrenaline={adrenaline}.")
            next_log = now + 1.0
        if ball and recharged:
            return NS.SUCCESS
        if ball and first_hex_in_ball:
            _log("First Mark target is still hexed inside the ball; spike without waiting for a second Mark.")
            return NS.SUCCESS
        if ball and 0.0 < hp <= 0.75:
            _log("Health dropping with the pack balled; proceed to defensive stance and spike.", True)
            return NS.SUCCESS
        if now - started >= 10.0:
            # AutoIt only casts a second Mark if it is recharged; it never
            # adds another cooldown wait after the ball deadline.
            _log(f"Ball/MoP wait reached 10s; area={area}, earshot={earshot}; continue to spike.", True)
            return NS.SUCCESS
        if now >= next_unstuck and not ball:
            # Match the source's periodic stuck command; never move off wall.
            Player.SendChatCommand("stuck")
            next_unstuck = now + 2.5
            _log("Requested /stuck while waiting for the ball.")
        return NS.RUNNING
    return BehaviorTree(BehaviorTree.ActionNode(name="Wait for Mark of Pain and Raptor ball", action_fn=tick))


def _whirlwind_spike() -> BehaviorTree:
    started: float | None = None
    next_send = next_log = 0.0
    low_since: float | None = None

    def tick() -> NS:
        nonlocal started, next_send, next_log, low_since
        now = time.monotonic()
        if started is None:
            started = now
            _log(f"Spiking {len(_foes(Range.Earshot.value))} foes.")
        count = len(_foes(Range.Earshot.value))
        if count <= SPIKE_SURVIVORS:
            low_since = now if low_since is None else low_since
            if now - low_since >= 0.5:
                _log(f"Spike finished: {count} foes in earshot, Whirlwind requests={state.spike_attempts}.")
                return NS.SUCCESS
        else:
            low_since = None
        if now - started >= 20.0:
            state.last_failure = f"Whirlwind deadline: {count} foes left, requests={state.spike_attempts}."
            _log(state.last_failure, True)
            return NS.SUCCESS  # allow the AutoIt loot/result check
        if now >= next_log:
            _log(f"Spike: {count} foes, Whirlwind ready={_ready(7)}.")
            next_log = now + 1.0
        if count > SPIKE_SURVIVORS and now >= next_send and _ready(7) and _can_send():
            target = _whirlwind_target()
            if not target and now - started >= 2.0:
                target = Utils.GetFirstFromArray(AgentArray.Sort.ByDistance(
                    _raptors(Range.Area.value) or _foes(Range.Area.value), Player.GetXY()))
                if target:
                    _log("No adjacent target; using nearest Raptor in Area range (may move).", True)
            if target:
                SkillBar.UseSkill(7, target)
                state.spike_attempts += 1
                next_send = now + 0.35
                _log(f"Whirlwind Attack request #{state.spike_attempts}: target={target}.")
        return NS.RUNNING
    return BehaviorTree(BehaviorTree.ActionNode(name="Whirlwind Attack retry until <=10 foes", action_fn=tick))


def _combat() -> BehaviorTree:
    # W/N spike: 2 > 3 > 5 > 4 > ball > 1 > 2 > 6 > adrenaline > 8 > 7.
    return BT.Sequence("W/N adaptive AutoIt spike", children=[
        _player_cast(2, timeout=1.5, optional=True), BT.Wait(50),
        _player_cast(3), BT.Wait(50),
        _player_cast(5), BT.Wait(50),
        _player_cast(4), BT.Wait(50),
        _pack_and_mark_wait(),
        _player_cast(1, _second_mark_target, timeout=3.0, mark="mark_target", optional=True),
        _player_cast(2, timeout=1.5, optional=True),
        _player_cast(6), BT.Wait(50),
        BT.Selector(name="Wait up to 10s for Whirlwind adrenaline", children=[
            BehaviorTree.WaitUntilNode(
                name="Whirlwind adrenaline ready", timeout_ms=10000, throttle_interval_ms=0,
                condition_fn=lambda: NS.SUCCESS if Routines.Checks.Skills.HasEnoughAdrenalineBySlot(7) else NS.RUNNING,
            ),
            BT.LogMessage("Whirlwind adrenaline wait reached 10s; spike will continue waiting.", MODULE_NAME),
        ]),
        _player_cast(8, timeout=2.0, optional=True), BT.Wait(50),
        _whirlwind_spike(),
        BT.Wait(1000),
    ])


# Defensive loot and run completion

def _loot_defense() -> None:
    # AutoIt RaptorsSurvive: defensive skills only while collecting loot.
    now = time.monotonic()
    if now < state.loot_defense_next or not _foes(Range.Nearby.value):
        return
    if not _can_send():
        return
    for slot in (2, 8, 6, 4):
        if _ready(slot):
            SkillBar.UseSkillTargetless(slot)
            state.loot_defense_next = now + 0.35
            _log(f"Loot defense: {SKILL_NAMES[slot - 1]}.")
            return
    state.loot_defense_next = now + 0.25


def _check_farm_result() -> NS:
    state.survivors = len(_foes(Range.Spellcast.value))
    state.last_kills = max(state.last_kills, int(Map.GetFoesKilled()))
    # Same success threshold as source (<=4 survivors), plus evidence of
    # actual combat to avoid declaring success when no pack was gathered.
    state.clear_ok = state.survivors <= SUCCESS_SURVIVORS and state.last_kills > 0
    if state.clear_ok:
        state.last_failure = ""
        _log(f"AutoIt farm success: {state.survivors} survivors, {state.last_kills} kills.")
    else:
        state.last_failure = f"AutoIt farm incomplete: {state.survivors} survivors, kills={state.last_kills}."
        _log(state.last_failure, True)
    return NS.SUCCESS


def _wait_for_requested_loot() -> BehaviorTree:
    started = 0.0
    clear_since = 0.0
    seen = False

    def tick() -> NS:
        nonlocal started, clear_since, seen
        now = time.monotonic()
        started = started or now
        tree = ensure_botting_tree()
        if not tree.IsHeadlessHeroAIEnabled() or tree.IsCombatEnabled() or not tree.IsLootingEnabled():
            state.last_failure = "Headless loot policy was changed during the loot phase."
            return NS.FAILURE
        _loot_defense()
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

    return BehaviorTree(BehaviorTree.ActionNode(name="Wait For LootFilter Requested Loot", action_fn=tick))


def _loot() -> BehaviorTree:
    if not state.session_loot:
        return BT.Succeeder("Loot disabled")
    children: list[BehaviorTree | BehaviorTree.Node] = []
    if state.session_bones:
        if SAURIAN_BONE not in LootFilters().live.added_model_ids:
            state.added_bones = True
        children.append(BT.AddModelToLootWhitelist(SAURIAN_BONE))
    children.extend([
        BehaviorTree.ActionNode(name="Enable headless loot, disable combat", action_fn=_loot_ai_on),
        _wait_for_requested_loot(),
        BehaviorTree.ActionNode(name="Disable headless HeroAI and loot", action_fn=_farm_ai_off),
    ])
    return BT.Sequence("Loot using only headless HeroAI", children=children)


def _make_return_tree() -> BehaviorTree:
    """Local return transaction, ticked outside the planner's wipe gate."""
    next_return = 0.0

    def wait_for_outpost() -> NS:
        nonlocal next_return
        if not Map.IsMapReady():
            return NS.RUNNING
        if Map.IsOutpost() and Map.GetMapID() == RATA_SUM and Party.IsPartyLoaded():
            return NS.SUCCESS
        now = time.monotonic()
        if _field() and Party.IsPartyDefeated() and now >= next_return:
            # This is the native defeat-screen action, not shrine revival.
            Party.ReturnToOutpost()
            next_return = now + 1.0
            _log("Party defeated: requesting return to Rata Sum.")
        return NS.RUNNING

    travel = BT.Sequence("Travel fallback", children=[
        BT.Travel(target_map_id=RATA_SUM, log=True), BT.WaitForMapLoad(RATA_SUM),
    ])
    if Map.IsMapReady() and Map.IsOutpost() and Map.GetMapID() == RATA_SUM and Party.IsPartyLoaded():
        return BT.Succeeder("Already at Rata Sum")
    if not _field():
        return travel
    return BT.Selector(name="Local resign and return", children=[
        BT.Sequence("Resign immediately", children=[
            RoutinesBT.Party.Resign(log=True, aftercast_ms=0),
            BehaviorTree.WaitUntilNode(
                name="Wait for Rata Sum or return after defeat",
                condition_fn=wait_for_outpost, timeout_ms=RECOVERY_RETURN_TIMEOUT_MS,
                throttle_interval_ms=100,
            ),
        ]),
        travel,
    ])


def _return_outpost() -> BehaviorTree:
    def request() -> NS:
        if Map.IsMapReady() and Map.IsOutpost() and Map.GetMapID() == RATA_SUM:
            return NS.SUCCESS
        # A normal return uses the same independent transaction as a death.
        state.recovery_requested = True
        return NS.RUNNING
    return BehaviorTree(BehaviorTree.ActionNode(name="Request local return", action_fn=request))


def _tick_return(tree: BottingTree) -> None:
    if state.recovery_tree is None:
        _farm_ai_off()
        state.recovery_requested = False
        _reset_health_monitor()
        state.step = RETURN_STEP
        state.recovery_tree = _make_return_tree()
    result = state.recovery_tree.tick()
    if result == NS.RUNNING:
        return
    state.recovery_tree = None
    if result != NS.SUCCESS:
        state.stop_reason = "Unable to return to Rata Sum. Return manually."
    elif not tree.RestartFromNamedPlannerStep(RETURN_STEP, auto_start=False):
        state.stop_reason = "Recovery step unavailable. Return to Rata Sum manually."


# Native named planner and widget lifecycle

def get_execution_steps() -> list[tuple[str, Callable[[], BehaviorTree]]]:
    steps = [
        ("Initialize Bot", lambda: _guard("Initialize Bot", _prepare, 150.0)),
        ("Enter Riven Earth", lambda: _guard("Enter Riven Earth", lambda: BT.Sequence("Enter", children=[
            BT.Move(OUTPOST_APPROACH, pause_on_combat=False, tolerance=100.0),
            BT.MoveAndExitMap(OUTPOST_EXIT, target_map_id=RIVEN_EARTH), BT.Wait(1200),
            BehaviorTree.WaitUntilNode(
                name="Confirm HM field", throttle_interval_ms=0,
                condition_fn=lambda: NS.SUCCESS if _field() and Party.IsHardMode() else NS.RUNNING,
            ),
            _verify_field_hero(),
            RoutinesBT.Party.SetHeroSkillAI(1, HERO_SKILLS, enabled=False, log=True, aftercast_ms=0),
            RoutinesBT.Party.ForceHeroState(2, log=True, aftercast_ms=0),
            # Keep this local: BTParty.UnflagAllHeroes also writes multibox flags.
            BehaviorTree.ActionNode(name="Unflag local heroes", action_fn=_unflag_local_heroes),
            BT.Wait(700),
        ]), 45.0, recover=True)),
        ("Hero running buffs", lambda: _guard("Hero running buffs", lambda: BT.Sequence("AutoIt initial hero buffs", children=[
            _hero_cast(1), BT.Wait(1200), _hero_cast(2),
        ]), 12.0, True, True)),
        ("Asura blessing", lambda: _guard("Asura blessing", _asura_blessing, 45.0, True, True)),
        ("Approach Cave", lambda: _guard("Approach Cave", _approach, 45.0, True, True)),
        ("First Mark of Pain", lambda: _guard("First Mark of Pain", _first_mark, 32.0, True, True)),
        ("Gather Raptors", lambda: _guard("Gather Raptors", _pull, 100.0, True, True)),
        ("Clear Raptors", lambda: _guard("Clear Raptors", _combat, 65.0, True, True)),
        ("Loot", lambda: _guard("Loot", _loot, LOOT_TIMEOUT + 5.0, True, True)),
        ("Check Farm Result", lambda: _guard("Check Farm Result", lambda: BehaviorTree(BehaviorTree.ActionNode(name="Check survivors", action_fn=_check_farm_result)), 5.0, True, True)),
        (RETURN_STEP, lambda: _guard(RETURN_STEP, _return_outpost, 55.0)),
        ("Record Run", lambda: BehaviorTree(BehaviorTree.ActionNode(name="Record run statistics", action_fn=_finish_attempt))),
    ]
    return steps


def ensure_botting_tree() -> BottingTree:
    global botting_tree
    if botting_tree is None:
        botting_tree = BottingTree.Create(
            MODULE_NAME, main_routine=get_execution_steps(), routine_name="RaptorWarriorSequence",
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
        # Create installs a default wipe recovery service after configure_fn.
        # This solo farm already owns retry/return-to-outpost, and no upkeep
        # services were configured. Do not let two recovery owners compete.
        botting_tree.ClearServiceTrees()
        # Start with headless off; the native widget policy owns its saved state.
        # Do not call DisableHeroAITree() here: it only builds a BT node.
        botting_tree.headless_heroai_enabled = False
        botting_tree.SetHeroAIStateLogging(False)
    return botting_tree


def _draw_config() -> None:
    global loot_enabled, loot_saurian_bones
    tree = ensure_botting_tree()
    if tree.IsStarted():
        PyImGui.text_wrapped("Stop the BT to change options. Loot settings are locked for this session.")
    else:
        new_loot = PyImGui.checkbox("Loot (active loot filters)", loot_enabled)
        if new_loot != loot_enabled:
            loot_enabled = new_loot
            if settings is not None:
                settings.set("Farm", "loot", loot_enabled)
        if loot_enabled:
            new_bones = PyImGui.checkbox("Always include Saurian Bones", loot_saurian_bones)
            if new_bones != loot_saurian_bones:
                loot_saurian_bones = new_bones
                if settings is not None:
                    settings.set("Farm", "saurian_bones", loot_saurian_bones)
    PyImGui.text_wrapped("Start as a solo level-20 Warrior. Loads the new AutoIt W/N and P/Rt templates, adds General Morgahn if needed, sets Asura title. Equip a physical sword and tactics shield manually; use appropriate sword/tactics runes.")
    PyImGui.text_wrapped("HeroAI stays OFF while farming. Optional loot uses headless HeroAI with combat OFF and the active LootFilter.")
    PyImGui.text_wrapped("Stops after three consecutive incomplete runs.")
    PyImGui.text(f"W/N: {PLAYER_TEMPLATE}")
    PyImGui.text(f"Hero P/Rt: {HERO_TEMPLATE}")


def _draw_stats() -> None:
    PyImGui.text(f"Step: {state.step}")
    PyImGui.text(f"Attempts: {state.attempts} | Complete: {state.completed} | Incomplete: {state.incomplete}")
    PyImGui.text(f"Deaths: {state.deaths}")
    PyImGui.separator()
    PyImGui.text(f"Last run: {state.last_seconds:.1f}s")
    PyImGui.text(f"Best successful run: {state.best_seconds:.1f}s")
    PyImGui.text(f"Kills: {state.last_kills} | Peak pack: {state.peak_pack} | Boss dead: {state.boss_cleared}")
    PyImGui.text(f"Mark targets: {state.first_mark_target} / {state.mark_target}")
    PyImGui.text(f"Whirlwind requests: {state.spike_attempts} | Survivors after loot: {state.survivors}")
    if state.last_failure:
        PyImGui.text_wrapped(f"Last issue: {state.last_failure}")
    if state.stop_reason:
        PyImGui.text_wrapped(f"Stopped: {state.stop_reason}")
    PyImGui.text_wrapped("Counters reset on widget reload.")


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
        state.active = False
        state.recovery_requested = False
        state.recovery_tree = None
        if state.added_bones:
            # The live model additions are not persisted; remove only ours.
            LootFilters().live.added_model_ids.discard(SAURIAN_BONE)
            state.added_bones = False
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
    PyImGui.text("Raptor Farm Warrior BT - W/N Hard Mode farm")
    PyImGui.text("One P/Rt support hero buffs then retreats. Optional loot.")
    PyImGui.end_tooltip()


def main() -> None:
    global settings, loot_enabled, loot_saurian_bones
    if settings is None:
        settings = Settings(INI_PATH, "account")
        loot_enabled = settings.get_bool("Farm", "loot", True)
        loot_saurian_bones = settings.get_bool("Farm", "saurian_bones", True)
    tree = ensure_botting_tree()
    if tree.IsStarted() and not tree.IsPaused() and state.recovery_tree is not None:
        try:
            _tick_return(tree)
        except Exception as exc:
            state.stop_reason = f"Return to Rata Sum: {type(exc).__name__}: {exc}"
            _log(traceback.format_exc(), True)
    elif tree.IsStarted() and not tree.IsPaused() and Map.IsMapReady() and Party.IsPartyLoaded():
        if not state.active:
            _start_session()
        try:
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
                elif health_ready:
                    foes = _raptors()
                    state.peak_pack = max(state.peak_pack, len(foes))
                    seen = _boss_in_compass()
                    if seen:
                        state.boss_agent = seen
                    if state.boss_agent and Agent.IsValid(state.boss_agent) and Agent.IsDead(state.boss_agent):
                        state.boss_cleared = True
            else:
                _reset_health_monitor()
            if health_ready and not state.recovery_requested and not state.stop_reason:
                tree.tick()
            if state.recovery_requested and not state.stop_reason:
                # Send native resign during this very tick, even when the main
                # planner is suspended by the core's wipe/defeat gate.
                _tick_return(tree)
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
