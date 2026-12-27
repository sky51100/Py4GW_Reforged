from __future__ import annotations
import re
import math
import time
import unicodedata

from Py4GWCoreLib import (
    Agent,
    AgentArray,
    ConsoleLog,
    GLOBAL_CACHE,
    Inventory,
    Item,
    Map,
    Party,
    Player,
    Routines,
    SharedCommandType,
    Utils,
)
from Py4GWCoreLib.py4gwcorelib_src.Settings import Settings
from Py4GWCoreLib.BottingTree import BottingTree
from Py4GWCoreLib.botting_tree_src.account_config import BottingTreeAccountConfig
from Py4GWCoreLib.routines_src.behaviourtrees_src.shared import BTShared
from Py4GWCoreLib.enums import ModelID, Range
from Py4GWCoreLib.enums_src.Item_enums import SalvageMode
from Py4GWCoreLib.py4gwcorelib_src.system_settings.loot_filters import LootFilters
from Py4GWCoreLib.native_src.internals.types import Vec2f
from Py4GWCoreLib.py4gwcorelib_src.BehaviorTree import BehaviorTree
from Py4GWCoreLib.routines_src.BehaviourTrees import BT as RoutinesBT
from Sources.ApoSource.ApoBottingLib import wrappers as BT
import PyImGui
import PySystem

BOT_NAME = "Dragon Moss Fiber Farm BT"
MODULE_ICON = "Textures\\Module_Icons\\Dragon_Moss_Fiber_Farm.png"

ANJEKAS_SHRINE = 349
DRAZACH_THICKET = 195
MAATU_KEEP = 283
EMBARK_BEACH = 857

SKILL_TEMPLATE = "OgcUcXs5lPPCMkjO7AyKDdCnnDA"

RETURN_SLOT = 1
SERPENTS_QUICKNESS_SLOT = 2
SHADOW_FORM_SLOT = 3
SHROUD_OF_DISTRESS_SLOT = 4
STORM_CHASER_SLOT = 5
SHADOW_OF_HASTE_SLOT = 6
WHIRLING_DEFENSE_SLOT = 7
WINNOWING_SLOT = 8

SHADOW_FORM_SKILL_ID = 826
SHROUD_OF_DISTRESS_SKILL_ID = 1031
SHADOW_OF_HASTE_SKILL_ID = 929
DRAGON_MOSS_MODEL_ID = 3722

RETURN_TARGET_COORD = (-8361.0, 18604.0)
POST_RETURN_COORD = (-7924.0, 18281.0)
STORM_CHASER_COORD = (-6900, 17396)
POST_RETURN_DEFENSE_TRIGGER_COORD = (-6785.0, 17299.0)
SHADOW_OF_HASTE_ANCHOR = (-6229, 17191)
WINNOWING_COORD = (-6604.0, 18585.0)
OUTPOST_EXIT_COORD = (-11209.0, -23100.0)

BALLING_PATH = [
    STORM_CHASER_COORD,
    (-5810, 16357),
    (-4765, 15553),
    (-5666, 15647),
    (-5897, 16728),
    SHADOW_OF_HASTE_ANCHOR,
]

MAATU_XUNLAI_COORD = (-11545.0, 13089.0)
KWAT_NPC_NAME = "Kwat"
KWAT_NPC_COORD = (3589.15, 101.18)

MIN_FREE_SLOTS = 5
MERCHANT_RULES_WIDGET_NAME = "MerchantRules"
MERCHANT_TIMEOUT_MS = 240_000
MERCHANT_RETRY_COUNT = 2

KILL_TIMEOUT_MS = 20000
LOOT_SETTLE_MS = 9000
MAP_LOAD_TIMEOUT_MS = 20000
MOVEMENT_TIMEOUT_MS = 15000
MOVE_TOLERANCE = 125
LOOT_RANGE = 2000.0
RETURN_TARGET_SEARCH_RADIUS = 1200.0
RETURN_CAST_RANGE = Range.Spellcast.value
RETURN_CAST_BUFFER = 75.0
DEFENSE_TRIGGER_TOLERANCE = 175
KILL_CONFIRM_RANGE = Range.Nearby.value
KILL_CLEAR_POLLS_REQUIRED = 3

DRAGON_ROOT_MODEL_ID = ModelID.Dragon_Root.value
PLANT_FIBER_MODEL_ID = ModelID.Plant_Fiber.value
BONE_MODEL_ID = ModelID.Bone.value
SCROLL_OF_RESURRECTION_MODEL_ID = ModelID.Scroll_Of_Resurrection.value
SCROLL_CRAFT_GOLD_COST = 250
SCROLL_CRAFT_FIBER_COST = 25
SCROLL_CRAFT_BONE_COST = 25
SCROLL_CRAFT_SKILL_POINTS_COST = 1
CRAFTING_THRESHOLD_OPTIONS = [250, 500, 750, 1000]
MIN_CRAFTING_GOLD_ON_CHARACTER = 20000
MAX_CRAFTING_GOLD_ON_CHARACTER = 100000
XUNLAI_INTERACT_TOLERANCE = 225.0
KWAT_CLOSE_ENOUGH_DISTANCE = 200.0
KWAT_MAX_REACH_ATTEMPTS = 5
KWAT_MOVE_TIMEOUT_MS = 3000
SPECIAL_LOOT_MODEL_IDS = {
    22751,
    ModelID.Golden_Egg.value,
    ModelID.Chocolate_Bunny.value,
}
MATERIAL_MODEL_IDS = {DRAGON_ROOT_MODEL_ID, PLANT_FIBER_MODEL_ID, ModelID.Spiritwood_Plank.value}
VALUABLE_DYE_COLORS = {10, 12}
SETTINGS_PATH = "Bots/Farmers/Materials/Fiber"
SETTINGS_FILE = "dragon_moss_fiber_farmer.ini"
SETTINGS_SECTION_CRAFTING = "Crafting Rotation"
SETTINGS_SECTION_INVENTORY = "Inventory"


class FarmRuntime:
    def __init__(self) -> None:
        self.failed_phase: str = ""
        self.completed_runs: int = 0
        self.failed_runs: int = 0
        self.last_run_succeeded: bool = False
        self.xp_total = 0
        self.xp_last_run = 0
        self.xp_run_start = 0
        self.xp_completed_total = 0
        self.xp_completed_count = 0
        self.xp_previous = None
        self.xp_character = ""
        self.xp_elapsed = 0.0
        self.xp_tick = None
        self.xp_available = False
        self.run_pending: bool = False
        self.upkeep_enabled = False
        self.explicit_cast = False
        self.upkeep_cast_active = False
        self.return_target = 0
        self.merchant_runs = 0
        self.merchant_status = "Idle"
        self.merchant_retry_safe = True
        self.merchant_cleanup_required = False
        self.pause_reason = ""
        self.crafting_rotation_status: str = "Idle"
        self.farmer_character_name: str = ""


class CraftingRotationSettings:
    def __init__(self) -> None:
        self.ini_key: str = ""
        self.loaded: bool = False
        self.use_xp_scroll: bool = False
        self.enable_crafting_rotation: bool = False
        self.fiber_threshold: int = 250
        self.bones_threshold: int = 250
        self.auto_salvage_dragon_root_on_town_return: bool = False


runtime = FarmRuntime()
rotation_settings = CraftingRotationSettings()
initialized = False
botting_tree: BottingTree | None = None

def ensure_rotation_settings_loaded() -> None:
    if rotation_settings.loaded:
        return

    ini_key = Settings(f"{SETTINGS_PATH}/{SETTINGS_FILE}", "account").name
    if not ini_key:
        return

    rotation_settings.ini_key = ini_key
    cfg = Settings(ini_key, "account")

    rotation_settings.enable_crafting_rotation = cfg.get_bool(
        SETTINGS_SECTION_CRAFTING,
        "Enable",
        False,
    )
    rotation_settings.fiber_threshold = sanitize_threshold(
        cfg.get_int(
            SETTINGS_SECTION_CRAFTING,
            "FiberThreshold",
            250,
        )
    )
    rotation_settings.bones_threshold = sanitize_threshold(
        cfg.get_int(
            SETTINGS_SECTION_CRAFTING,
            "BonesThreshold",
            250,
        )
    )
    rotation_settings.auto_salvage_dragon_root_on_town_return = cfg.get_bool(
        SETTINGS_SECTION_INVENTORY,
        "AutoSalvageDragonRootOnTownReturn",
        False,
    )
    rotation_settings.use_xp_scroll = cfg.get_bool("Farm", "UseXPScroll", False)
    rotation_settings.loaded = True


def sanitize_threshold(value: int) -> int:
    if value in CRAFTING_THRESHOLD_OPTIONS:
        return value
    return CRAFTING_THRESHOLD_OPTIONS[0]


_ROTATION_SETTING_NAME_MAP = {
    "enable_crafting_rotation": "Enable",
    "fiber_threshold": "FiberThreshold",
    "bones_threshold": "BonesThreshold",
    "auto_salvage_dragon_root_on_town_return": "AutoSalvageDragonRootOnTownReturn",
}


def save_rotation_setting(var_name: str, value, section: str) -> None:
    ensure_rotation_settings_loaded()
    if not rotation_settings.ini_key:
        return
    cfg = Settings(rotation_settings.ini_key, "account")
    cfg.set(section, _ROTATION_SETTING_NAME_MAP.get(var_name, var_name), value)


def get_total_material_count(model_id: int) -> int:
    return GLOBAL_CACHE.Inventory.GetModelCount(model_id) + GLOBAL_CACHE.Inventory.GetModelCountInStorage(model_id)


def should_start_crafting_rotation() -> bool:
    ensure_rotation_settings_loaded()
    if not rotation_settings.enable_crafting_rotation:
        return False

    return (
        get_total_material_count(PLANT_FIBER_MODEL_ID) >= rotation_settings.fiber_threshold
        and get_total_material_count(BONE_MODEL_ID) >= rotation_settings.bones_threshold
    )


def set_crafting_rotation_status(status: str) -> None:
    runtime.crafting_rotation_status = status


def get_threshold_combo_index(value: int) -> int:
    try:
        return CRAFTING_THRESHOLD_OPTIONS.index(value)
    except ValueError:
        return 0


def update_xp_stats() -> None:
    now = time.monotonic()
    if runtime.run_pending and runtime.xp_tick is not None:
        runtime.xp_elapsed += min(now - runtime.xp_tick, 2.0)
    runtime.xp_tick = now if runtime.run_pending else None
    if not runtime.run_pending or Map.IsMapLoading() or not Routines.Checks.Map.MapValid():
        return
    try:
        name = Player.GetName() or ""
        if not name or (runtime.farmer_character_name and name != runtime.farmer_character_name):
            return
        xp = int(Player.GetExperience())
        if xp <= 0:
            return
        runtime.xp_available = True
        if runtime.xp_previous is not None and runtime.xp_character == name:
            runtime.xp_total += max(0, xp - runtime.xp_previous)
        runtime.xp_previous = xp
        runtime.xp_character = name
    except Exception:
        runtime.xp_available = False


def draw_xp_stats() -> None:
    PyImGui.separator()
    PyImGui.text("Experience statistics")
    if runtime.xp_available:
        rate = runtime.xp_total * 3600 / max(runtime.xp_elapsed, 1)
        average = runtime.xp_completed_total / max(runtime.xp_completed_count, 1)
        PyImGui.text(f"XP gained: {runtime.xp_total:,}")
        PyImGui.text(f"XP/hour (active runs): {rate:,.0f}")
        PyImGui.text(f"XP/run (successful): {average:,.0f}")
        PyImGui.text(f"Last run XP: {runtime.xp_last_run:,}")
    else:
        PyImGui.text("XP counter unavailable / waiting for first run")
    if PyImGui.button("Reset all statistics"):
        runtime.completed_runs = runtime.failed_runs = 0
        runtime.merchant_runs = 0
        runtime.xp_total = runtime.xp_last_run = runtime.xp_run_start = 0
        runtime.xp_completed_total = runtime.xp_completed_count = 0
        runtime.xp_elapsed = 0.0
        runtime.xp_tick = time.monotonic() if runtime.run_pending else None
        runtime.xp_previous = None
        update_xp_stats()


def draw_settings_content() -> None:
    ensure_rotation_settings_loaded()
    use_scroll = PyImGui.checkbox("Use XP Scroll", rotation_settings.use_xp_scroll)
    if use_scroll != rotation_settings.use_xp_scroll:
        rotation_settings.use_xp_scroll = use_scroll
        save_rotation_setting("UseXPScroll", use_scroll, "Farm")
    PyImGui.text("Dragon Moss Crafting Settings")
    PyImGui.separator()
    PyImGui.text("Merchant Rules maintenance: fewer than 5 free inventory slots")

    if not rotation_settings.ini_key:
        PyImGui.text("Waiting for account settings to become available...")
        return

    enable_crafting = PyImGui.checkbox("Enable automatic crafting", rotation_settings.enable_crafting_rotation)
    if enable_crafting != rotation_settings.enable_crafting_rotation:
        rotation_settings.enable_crafting_rotation = enable_crafting
        save_rotation_setting("enable_crafting_rotation", enable_crafting, SETTINGS_SECTION_CRAFTING)

    fiber_index = get_threshold_combo_index(rotation_settings.fiber_threshold)
    new_fiber_index = PyImGui.combo("Fiber threshold", fiber_index, [str(value) for value in CRAFTING_THRESHOLD_OPTIONS])
    if new_fiber_index != fiber_index:
        rotation_settings.fiber_threshold = CRAFTING_THRESHOLD_OPTIONS[new_fiber_index]
        save_rotation_setting("fiber_threshold", rotation_settings.fiber_threshold, SETTINGS_SECTION_CRAFTING)

    bones_index = get_threshold_combo_index(rotation_settings.bones_threshold)
    new_bones_index = PyImGui.combo("Bones threshold", bones_index, [str(value) for value in CRAFTING_THRESHOLD_OPTIONS])
    if new_bones_index != bones_index:
        rotation_settings.bones_threshold = CRAFTING_THRESHOLD_OPTIONS[new_bones_index]
        save_rotation_setting("bones_threshold", rotation_settings.bones_threshold, SETTINGS_SECTION_CRAFTING)

    salvage_dragon_root = PyImGui.checkbox(
        "Auto salvage Dragon Root on town return",
        rotation_settings.auto_salvage_dragon_root_on_town_return,
    )
    if salvage_dragon_root != rotation_settings.auto_salvage_dragon_root_on_town_return:
        rotation_settings.auto_salvage_dragon_root_on_town_return = salvage_dragon_root
        save_rotation_setting(
            "auto_salvage_dragon_root_on_town_return",
            salvage_dragon_root,
            SETTINGS_SECTION_INVENTORY,
        )



def draw_statistics() -> None:
    PyImGui.text(f"Successful runs: {runtime.completed_runs}")
    PyImGui.text(f"Failed runs: {runtime.failed_runs}")
    draw_xp_stats()
    PyImGui.separator()
    PyImGui.text(f"Fiber available: {get_total_material_count(PLANT_FIBER_MODEL_ID)}")
    PyImGui.text(f"Bones available: {get_total_material_count(BONE_MODEL_ID)}")
    PyImGui.text(f"Dragon Root available: {get_total_material_count(DRAGON_ROOT_MODEL_ID)}")
    PyImGui.text(f"Crafting status: {runtime.crafting_rotation_status}")
    PyImGui.text(f"Merchant Rules runs: {runtime.merchant_runs}")
    PyImGui.text(f"Merchant Rules: {runtime.merchant_status}")
    PyImGui.text(f"Free inventory slots: {Inventory.GetFreeSlotCount()}")
    if runtime.pause_reason:
        PyImGui.text(f"Paused: {runtime.pause_reason}")


def calculate_scroll_crafting_batch_count(
    fiber_count: int,
    bone_count: int,
    gold_amount: int,
    skill_points: int,
) -> int:
    return min(
        fiber_count // SCROLL_CRAFT_FIBER_COST,
        bone_count // SCROLL_CRAFT_BONE_COST,
        gold_amount // SCROLL_CRAFT_GOLD_COST,
        skill_points // SCROLL_CRAFT_SKILL_POINTS_COST,
    )


def calculate_inventory_scroll_crafting_batch_count() -> int:
    current_fiber = GLOBAL_CACHE.Inventory.GetModelCount(PLANT_FIBER_MODEL_ID)
    current_bones = GLOBAL_CACHE.Inventory.GetModelCount(BONE_MODEL_ID)
    current_gold = Inventory.GetGoldOnCharacter()
    current_skill_points, _ = Player.GetSkillPointData()
    if Inventory.GetFreeSlotCount() <= 0 and GLOBAL_CACHE.Inventory.GetFirstModelID(SCROLL_OF_RESURRECTION_MODEL_ID) == 0:
        return 0
    return calculate_scroll_crafting_batch_count(
        current_fiber,
        current_bones,
        current_gold,
        current_skill_points,
    )


def get_inventory_material_stack_headroom(model_id: int) -> int:
    headroom = 0
    for item_id in GLOBAL_CACHE.Inventory.GetAllItemIdsByModelID(model_id):
        quantity = Item.Properties.GetQuantity(item_id)
        if 0 < quantity < 250:
            headroom += 250 - quantity
    return headroom


def calculate_balanced_material_withdraw_targets(gold_amount: int) -> tuple[int, int, int]:
    current_fiber = GLOBAL_CACHE.Inventory.GetModelCount(PLANT_FIBER_MODEL_ID)
    current_bones = GLOBAL_CACHE.Inventory.GetModelCount(BONE_MODEL_ID)
    storage_fiber = GLOBAL_CACHE.Inventory.GetModelCountInStorage(PLANT_FIBER_MODEL_ID)
    storage_bones = GLOBAL_CACHE.Inventory.GetModelCountInStorage(BONE_MODEL_ID)
    total_fiber = current_fiber + storage_fiber
    total_bones = current_bones + storage_bones
    current_skill_points, _ = Player.GetSkillPointData()

    extra_inventory_capacity = (
        Inventory.GetFreeSlotCount() * 250
        + get_inventory_material_stack_headroom(PLANT_FIBER_MODEL_ID)
        + get_inventory_material_stack_headroom(BONE_MODEL_ID)
    )

    max_scroll_count = min(
        total_fiber // SCROLL_CRAFT_FIBER_COST,
        total_bones // SCROLL_CRAFT_BONE_COST,
        gold_amount // SCROLL_CRAFT_GOLD_COST,
        current_skill_points // SCROLL_CRAFT_SKILL_POINTS_COST,
    )

    low = 0
    high = max_scroll_count
    best_scroll_count = 0

    while low <= high:
        mid = (low + high) // 2
        target_quantity = mid * SCROLL_CRAFT_FIBER_COST
        extra_needed = max(0, target_quantity - current_fiber) + max(0, target_quantity - current_bones)
        if (
            target_quantity <= total_fiber
            and target_quantity <= total_bones
            and extra_needed <= extra_inventory_capacity
        ):
            best_scroll_count = mid
            low = mid + 1
        else:
            high = mid - 1

    target_quantity = best_scroll_count * SCROLL_CRAFT_FIBER_COST
    target_fiber = max(current_fiber, target_quantity)
    target_bones = max(current_bones, target_quantity)
    return best_scroll_count, target_fiber, target_bones


def has_scroll_of_resurrection_offer() -> bool:
    return any(
        Item.GetModelID(item_id) == SCROLL_OF_RESURRECTION_MODEL_ID
        for item_id in GLOBAL_CACHE.Trading.Merchant.GetOfferedItems()
    )


def normalize_character_name(name: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(name or ""))
    normalized = " ".join(normalized.strip().split())
    return normalized.casefold()


def get_scroll_crafting_stop_reason() -> str:
    if GLOBAL_CACHE.Inventory.GetModelCount(PLANT_FIBER_MODEL_ID) < SCROLL_CRAFT_FIBER_COST:
        return "insufficient Fiber"
    if GLOBAL_CACHE.Inventory.GetModelCount(BONE_MODEL_ID) < SCROLL_CRAFT_BONE_COST:
        return "insufficient Bones"
    if Inventory.GetGoldOnCharacter() < SCROLL_CRAFT_GOLD_COST:
        return "insufficient gold"
    current_skill_points, _ = Player.GetSkillPointData()
    if current_skill_points < SCROLL_CRAFT_SKILL_POINTS_COST:
        return "insufficient skill points"
    if Inventory.GetFreeSlotCount() <= 0 and GLOBAL_CACHE.Inventory.GetFirstModelID(SCROLL_OF_RESURRECTION_MODEL_ID) == 0:
        return "insufficient inventory space"
    return "NPC interaction/crafting state"


def get_return_target() -> int:
    def nearest_to_anchor(agent_ids: list[int]) -> int:
        if not agent_ids:
            return 0
        agent_ids.sort(key=lambda agent_id: Utils.Distance(Agent.GetXY(agent_id), RETURN_TARGET_COORD))
        return agent_ids[0]

    ally_array = Routines.Agents.GetFilteredAllyArray(
        RETURN_TARGET_COORD[0],
        RETURN_TARGET_COORD[1],
        RETURN_TARGET_SEARCH_RADIUS,
        other_ally=True,
    )
    target = nearest_to_anchor(ally_array)
    if target:
        return target

    npc_target = Routines.Agents.GetNearestNPCXY(
        RETURN_TARGET_COORD[0],
        RETURN_TARGET_COORD[1],
        RETURN_TARGET_SEARCH_RADIUS,
    )
    if npc_target:
        return npc_target

    agent_array = AgentArray.GetAgentArray()
    fallback_targets = [
        agent_id
        for agent_id in agent_array
        if agent_id != Player.GetAgentID()
        and Agent.IsLiving(agent_id)
        and Agent.IsAlive(agent_id)
        and Utils.Distance(Agent.GetXY(agent_id), RETURN_TARGET_COORD) <= RETURN_TARGET_SEARCH_RADIUS
        and Agent.GetAllegiance(agent_id)[1] in {"Ally", "Neutral", "NPC/Minipet", "Spirit/Pet"}
    ]
    return nearest_to_anchor(fallback_targets)


def get_nearby_dragon_moss_count(max_distance: float) -> int:
    px, py = Player.GetXY()
    enemy_array = Routines.Agents.GetFilteredEnemyArray(px, py, max_distance)
    return sum(1 for agent_id in enemy_array if Agent.GetModelID(agent_id) == DRAGON_MOSS_MODEL_ID)








# V21: native model whitelist; V20 audited against sky51100/Py4GW_Reforged Work-Branch-(merchant-rules-updated).
# CoreLib BT operations are reused; local nodes only coordinate farm-specific policy.
NS = BehaviorTree.NodeState
SUCCESS, FAILURE, RUNNING = NS.SUCCESS, NS.FAILURE, NS.RUNNING


def now_ms() -> float:
    return time.monotonic() * 1000.0


def log(message: str, kind=PySystem.Console.MessageType.Info) -> None:
    ConsoleLog(BOT_NAME, message, kind)


def action(name, fn) -> BehaviorTree:
    def tick(_node):
        try:
            return FAILURE if fn() is False else SUCCESS
        except Exception as exc:
            log(f"{name}: {exc}", PySystem.Console.MessageType.Error)
            return FAILURE
    return BehaviorTree(BehaviorTree.ActionNode(name=name, action_fn=tick, aftercast_ms=0))


def condition(name, fn) -> BehaviorTree:
    return BehaviorTree(BehaviorTree.ConditionNode(name=name, condition_fn=lambda _node: bool(fn())))


def seq(name, *children) -> BehaviorTree:
    return BT.Sequence(name=name, children=list(children))


def select(name, *children) -> BehaviorTree:
    return BT.Selector(name=name, children=list(children))


def defer(name, fn) -> BehaviorTree:
    return BT.Subtree(name=name, subtree_fn=lambda _node: fn())


def fail(name) -> BehaviorTree:
    return BT.Failer(name)


def succeed(name) -> BehaviorTree:
    return BT.Succeeder(name)


def optional(name, predicate, factory) -> BehaviorTree:
    return defer(name, lambda: factory() if predicate() else succeed(name + " - skipped"))


def alive_in_farm() -> bool:
    player = Player.GetAgentID()
    return bool(player and Map.IsExplorable() and not Map.IsMapLoading()
                and Map.IsMapIDMatch(Map.GetMapID(), DRAZACH_THICKET)
                and not Agent.IsDead(player))


def here(map_id: int) -> bool:
    return bool(Routines.Checks.Map.MapValid() and not Map.IsMapLoading()
                and Map.IsMapIDMatch(Map.GetMapID(), map_id))











def poll(name, fn, timeout, interval=100, consecutive=1):
    def make():
        samples = 0
        def check():
            nonlocal samples
            samples = samples + 1 if fn() else 0
            return SUCCESS if samples >= consecutive else RUNNING
        return BehaviorTree(BehaviorTree.WaitUntilNode(
            name=name, condition_fn=check, throttle_interval_ms=interval, timeout_ms=timeout))
    return defer(name, make)


def native_waypoint(target, tolerance, timeout):
    # A caller-supplied single waypoint keeps the manual route exact. In this
    # CoreLib revision, strafe recovery is gated by pause_on_combat; don't
    # enable combat pause just to obtain strafing.
    return RoutinesBT.Movement.Move(
        x=float(target[0]), y=float(target[1]), tolerance=tolerance, timeout_ms=timeout,
        stall_threshold_ms=1200, pause_on_combat=False,
        path_points_override=[(float(target[0]), float(target[1]))],
        avoid_obstacles=False, avoid_gadgets=False, allow_strafe_recovery=False,
        allow_waypoint_jitter=False, progress_timeout=False, pause_on_combat_stance=False,
        log=False)


class BodyBlockMove(BehaviorTree.Node):
    """Farm-only decorator: use core movement for each leg, choose a lateral
    waypoint only if actual progress stops while combat movement is unpaused."""
    def __init__(self, name, target, tolerance, timeout, kill_approach):
        super().__init__(name=name, node_type="BodyBlockMove", node_category="decorator")
        self.target, self.tolerance, self.timeout = target, tolerance, timeout
        self.kill_approach = kill_approach
        self.started = None
        self.last_progress = 0.0
        self.last_position = None
        self.attempts = 0
        self.detour = False
        self.child = None

    def get_children(self):
        return [self.child.root] if self.child is not None else []

    def _set_child(self, target, tolerance, timeout, detour):
        if self.child is not None:
            self.child.reset()
        self.child = native_waypoint(target, tolerance, timeout)
        self.detour = detour

    def _tick_impl(self):
        if not alive_in_farm():
            return FAILURE
        t = now_ms()
        pos = Player.GetXY()
        dist = Utils.Distance(pos, self.target)
        if self.kill_approach and not GLOBAL_CACHE.Effects.HasEffect(Player.GetAgentID(), SHADOW_OF_HASTE_SKILL_ID):
            log("Kill approach: Shadow of Haste ended.", PySystem.Console.MessageType.Warning)
            return FAILURE
        if dist <= self.tolerance:
            if self.child is not None:
                self.child.reset()
            return SUCCESS
        if self.started is None:
            self.started = self.last_progress = t
            self.last_position = pos
            self._set_child(self.target, self.tolerance, self.timeout, False)
        if Utils.Distance(pos, self.last_position) >= 35:
            self.last_position = pos
            self.last_progress = t
        if t - self.started >= self.timeout:
            moss = get_nearby_dragon_moss_count(350) if self.kill_approach else 0
            log(f"{self.name} timeout: distance={dist:.0f}, detours={self.attempts}, moss={moss}.",
                PySystem.Console.MessageType.Warning)
            if self.child is not None:
                self.child.reset()
            return SUCCESS if self.kill_approach and dist <= 650 and moss > 0 else FAILURE
        if not self.detour and t - self.last_progress >= 1200:
            moss = get_nearby_dragon_moss_count(350) if self.kill_approach else 0
            if self.kill_approach and dist <= 650 and moss > 0:
                log(f"Kill approach blocked at {dist:.0f}; breaking stance with {moss} nearby moss.")
                self.child.reset()
                return SUCCESS
            dx, dy = self.target[0] - pos[0], self.target[1] - pos[1]
            length = max(math.hypot(dx, dy), 1.0)
            side = 1 if self.attempts % 2 == 0 else -1
            offset = 300 if self.attempts < 2 else 450
            waypoint = (pos[0] - side * dy / length * offset + dx / length * 100,
                        pos[1] + side * dx / length * offset + dy / length * 100)
            self.attempts += 1
            self.last_progress = t
            log(f"{self.name} detour {self.attempts}: distance={dist:.0f}, waypoint={waypoint}.")
            self._set_child(waypoint, 100, 1800, True)
        self.child.blackboard = self.blackboard
        result = self.child.tick()
        if result != RUNNING:
            if self.detour:
                self.last_progress, self.last_position = t, pos
                self._set_child(self.target, self.tolerance, max(1000, int(self.timeout - (t-self.started))), False)
                return RUNNING
            if result == SUCCESS and Utils.Distance(Player.GetXY(), self.target) <= self.tolerance:
                return SUCCESS
            # A native leg can time out early; retry only under the same hard budget.
            self._set_child(self.target, self.tolerance, max(1000, int(self.timeout - (t-self.started))), False)
        return RUNNING

    def reset(self):
        if self.child is not None:
            self.child.reset()
            self.child = None
        self.started = self.last_position = None
        self.last_progress = 0.0
        self.attempts = 0
        self.detour = False
        super().reset()


def move(name, xy, tolerance=MOVE_TOLERANCE, timeout=MOVEMENT_TIMEOUT_MS,
         detours=False, kill_approach=False, farm_only=True):
    if detours or kill_approach:
        return BehaviorTree(BodyBlockMove(name, xy, tolerance, timeout, kill_approach))
    def choose():
        target = xy() if callable(xy) else xy
        if target is None:
            return fail("No movement target")
        return native_waypoint(target, tolerance, timeout)
    return defer(name, choose)


def set_upkeep(enabled):
    runtime.upkeep_enabled = enabled




class CastSkill(BehaviorTree.Node):
    """Farm-specific serialization and bounded retries around native CastSkillSlot."""
    def __init__(self, name, slot, timeout, aftercast, target=None, upkeep=False):
        super().__init__(name=name, node_type="CastSkill", node_category="leaf")
        self.slot, self.timeout, self.aftercast = slot, timeout, aftercast
        self.target, self.upkeep = target, upkeep
        self.started = None
        self.next_poll = 0.0
        self.cast_node = None

    def get_children(self):
        return [self.cast_node.root] if self.cast_node is not None else []

    def _tick_impl(self):
        if not alive_in_farm():
            return FAILURE
        if not self.upkeep:
            runtime.explicit_cast = True
        t = now_ms()
        if self.started is None:
            self.started = t
        if self.cast_node is not None:
            self.cast_node.blackboard = self.blackboard
            state = self.cast_node.tick()
            if state == RUNNING:
                return RUNNING
            self.cast_node.reset()
            self.cast_node = None
            if state == SUCCESS:
                if not self.upkeep:
                    runtime.explicit_cast = False
                    log(f"Casted {self.name}.")
                return SUCCESS
            self.next_poll = t + 100
        if t - self.started > self.timeout:
            if not self.upkeep:
                runtime.explicit_cast = False
                log(f"{self.name}: cast timeout.", PySystem.Console.MessageType.Warning)
            return FAILURE
        if t < self.next_poll:
            return RUNNING
        self.next_poll = t + 100
        if self.target is not None:
            aid = self.target()
            if not aid or not Agent.IsValid(aid) or not Agent.IsAlive(aid):
                runtime.explicit_cast = False
                return FAILURE
            kwargs = {"target_agent_id": aid}
            if Utils.Distance(Player.GetXY(), Agent.GetXY(aid)) > RETURN_CAST_RANGE:
                return RUNNING
        else:
            kwargs = {}
        if not self.upkeep and runtime.upkeep_cast_active:
            return RUNNING
        if not Routines.Checks.Skills.IsSkillSlotReady(self.slot) or not Routines.Checks.Skills.CanCast():
            return RUNNING
        self.cast_node = RoutinesBT.Skills.CastSkillSlot(
            slot=self.slot, aftercast_delay=self.aftercast, log=not self.upkeep, **kwargs)
        return RUNNING

    def reset(self):
        if self.cast_node is not None:
            self.cast_node.reset()
            self.cast_node = None
        if not self.upkeep:
            runtime.explicit_cast = False
        self.started = None
        self.next_poll = 0.0
        super().reset()


def cast_skill(name, slot, timeout=8000, aftercast=750, target=None):
    return BehaviorTree(CastSkill(name, slot, timeout, aftercast, target))


class DefenseService(BehaviorTree.Node):
    """Concurrent native upkeep, serialized against explicit skill requests."""
    def __init__(self):
        super().__init__(name="Shadow Form / Shroud upkeep", node_type="DefenseService", node_category="decorator")
        self.child = None

    def get_children(self):
        return [self.child] if self.child is not None else []

    def _tick_impl(self):
        if not runtime.upkeep_enabled or not alive_in_farm():
            if self.child is not None:
                self.child.reset()
                self.child = None
            runtime.upkeep_cast_active = False
            return RUNNING
        if self.child is not None:
            # Explicit casts get priority if upkeep has not submitted a cast yet.
            if runtime.explicit_cast and self.child.cast_node is None:
                self.child.reset()
                self.child = None
                runtime.upkeep_cast_active = False
                return RUNNING
            self.child.blackboard = self.blackboard
            if self.child.tick() != RUNNING:
                self.child.reset()
                self.child = None
                runtime.upkeep_cast_active = False
            return RUNNING
        if runtime.explicit_cast or not Routines.Checks.Skills.CanCast():
            return RUNNING
        pid = Player.GetAgentID()
        effects = GLOBAL_CACHE.Effects
        if (not effects.HasEffect(pid, SHADOW_FORM_SKILL_ID)
                or effects.GetEffectTimeRemaining(pid, SHADOW_FORM_SKILL_ID) <= 3500):
            if Routines.Checks.Skills.IsSkillSlotReady(SHADOW_FORM_SLOT):
                self.child = CastSkill("Maintain Shadow Form", SHADOW_FORM_SLOT, 1800, 1750, upkeep=True)
                runtime.upkeep_cast_active = True
                return RUNNING
        if not effects.HasEffect(pid, SHROUD_OF_DISTRESS_SKILL_ID) and Routines.Checks.Skills.IsSkillSlotReady(SHROUD_OF_DISTRESS_SLOT):
            self.child = CastSkill("Maintain Shroud of Distress", SHROUD_OF_DISTRESS_SLOT, 1800, 1750, upkeep=True)
            runtime.upkeep_cast_active = True
        return RUNNING

    def reset(self):
        if self.child is not None:
            self.child.reset()
            self.child = None
        runtime.upkeep_cast_active = False
        super().reset()


class GuardedPhase(BehaviorTree.Node):
    """Failure routes to cleanup; subsequent farm phases are skipped, not run."""
    def __init__(self, name, child):
        super().__init__(name=name, node_type="FarmPhaseGuard", node_category="decorator")
        self.child = child.root
        self.started = None

    def get_children(self):
        return [self.child]

    def _tick_impl(self):
        if runtime.failed_phase:
            return SUCCESS
        if self.started is None:
            self.started = now_ms()
        state = FAILURE
        if alive_in_farm() and now_ms() - self.started < 120_000:
            self.child.blackboard = self.blackboard
            try:
                state = self.child.tick()
            except Exception as exc:
                log(f"{self.name}: {exc}", PySystem.Console.MessageType.Error)
        if state == FAILURE:
            self.child.reset()
            runtime.failed_phase = self.name
            set_upkeep(False)
            log(f"Phase failed: {self.name}; returning to Anjeka.", PySystem.Console.MessageType.Warning)
            return SUCCESS
        return state

    def reset(self):
        super().reset()
        self.child.reset()
        self.started = None


def guarded_phase(name, factory):
    return BehaviorTree(GuardedPhase(name, factory()))


def find_return_target():
    runtime.return_target = get_return_target()
    if not runtime.return_target:
        log("No Return anchor target found.", PySystem.Console.MessageType.Warning)
        return False
    return True


def return_target_xy():
    aid = runtime.return_target
    return Agent.GetXY(aid) if aid and Agent.IsValid(aid) and Agent.IsAlive(aid) else None


def return_anchor_tree():
    return seq("Return anchor", BT.Wait(500),
               action("Find Return target", find_return_target),
               move("Enter Return range", return_target_xy,
                    tolerance=RETURN_CAST_RANGE - RETURN_CAST_BUFFER, timeout=6000),
               cast_skill("Return", RETURN_SLOT, 8000, 750, lambda: runtime.return_target))


def setup_defenses_tree():
    return seq("Winnowing and Serpent's Quickness",
               cast_skill("Winnowing", WINNOWING_SLOT, 8000, 250),
               cast_skill("Serpent's Quickness", SERPENTS_QUICKNESS_SLOT, 8000, 300))


def activate_defenses_tree():
    # Shadow Form is mandatory; preserve V18's best-effort Shroud and Zojun.
    return seq("Cast defensive skills",
               cast_skill("Shadow Form", SHADOW_FORM_SLOT, 8000, 1750),
               select("Shroud of Distress", cast_skill("Shroud of Distress", SHROUD_OF_DISTRESS_SLOT, 2500, 1750), succeed("Shroud unavailable")),
               select("Zojun's Haste", cast_skill("Zojun's Haste", STORM_CHASER_SLOT, 2500, 250), succeed("Zojun unavailable")),
               action("Enable build upkeep", lambda: set_upkeep(True)))


def aggro_tree():
    return seq("Manual aggro and return",
               *(move(f"Aggro waypoint {i}", point, detours=True)
                 for i, point in enumerate(BALLING_PATH[1:], 1)))


def xp_scroll_tree():
    def choose():
        ensure_rotation_settings_loaded()
        if not rotation_settings.use_xp_scroll:
            return succeed("XP scroll disabled")
        names = ("Scroll_of_the_Lightbringer", "Scroll_of_Slayers_Insight", "Scroll_of_Heros_Insight")
        others = ("Scroll_of_Adventurers_Insight", "Scroll_of_Hunters_Insight",
                  "Scroll_of_Rampagers_Insight", "Scroll_of_Berserkers_Insight")
        try:
            normalize = lambda name: re.sub(r"[^a-z0-9]", "", name.lower())
            canonical = lambda name: normalize(name).removeprefix("scrollof").removeprefix("the")
            models = {canonical(name): member.value for name, member in ModelID.__members__.items()}
            pid = Player.GetAgentID()
            for name in (*names, *others):
                aliases = [name, name.removeprefix("Scroll_of_")]
                if name == names[0]:
                    aliases.append("Lightbringers_Insight")
                for alias in aliases:
                    effect_id = GLOBAL_CACHE.Skill.GetID(alias)
                    if effect_id and GLOBAL_CACHE.Effects.HasEffect(pid, effect_id):
                        return succeed("XP scroll already active")
            for name in names:
                model_id = models.get(canonical(name))
                item_id = GLOBAL_CACHE.Inventory.GetFirstModelID(model_id) if model_id else 0
                if not item_id:
                    continue
                effect_name = name.removeprefix("Scroll_of_").removeprefix("the_")
                if effect_name == "Lightbringer":
                    effect_name = "Lightbringers_Insight"
                effect_id = GLOBAL_CACHE.Skill.GetID(effect_name)
                def use_log():
                    log(f"XP scroll requested: {name}")
                def confirmed():
                    log("XP scroll effect confirmed: True")
                return seq("Use XP scroll", action("Log XP scroll", use_log),
                           RoutinesBT.Items.UseConsumable(model_id, effect_name=effect_name, aftercast_ms=100),
                           select("Confirm XP scroll (best effort)",
                                  seq("Confirmed", poll("XP effect", lambda: bool(effect_id and GLOBAL_CACHE.Effects.HasEffect(pid, effect_id)), 1000), action("Log XP effect", confirmed)),
                                  action("XP effect not confirmed", lambda: log("XP scroll effect confirmed: False"))))
            log("No supported XP scroll found in inventory.")
        except Exception as exc:
            log(f"XP scroll skipped: {exc}", PySystem.Console.MessageType.Warning)
        return succeed("No XP scroll used")
    return defer("Choose XP scroll", choose)


def kill_tree():
    return seq("Break stance and kill",
               BT.Wait(250),
               cast_skill("Whirling Defense", WHIRLING_DEFENSE_SLOT, 2500, 500),
               poll("Confirm Shadow of Haste break and return",
                    lambda: (not GLOBAL_CACHE.Effects.HasEffect(Player.GetAgentID(), SHADOW_OF_HASTE_SKILL_ID)
                             and Utils.Distance(Player.GetXY(), SHADOW_OF_HASTE_ANCHOR) <= 300), 1500),
               action("Confirm return", lambda: log("Shadow of Haste break and return confirmed: True")),
               poll("Kill window", lambda: get_nearby_dragon_moss_count(KILL_CONFIRM_RANGE) == 0,
                    KILL_TIMEOUT_MS, 500, KILL_CLEAR_POLLS_REQUIRED),
               action("Kill confirmed", lambda: log("Kill window completed. No nearby Dragon Moss remain.")))


class LootScope(BehaviorTree.Node):
    """Temporary farm additions to the existing native account LootFilters.
    Existing blacklist/type vetoes remain authoritative. No saved profile edits."""
    def __init__(self):
        super().__init__(name="Dragon Moss loot policy", node_type="LootScope", node_category="decorator")
        self.filters = None
        self.previous = None
        self.live = None
        self.child = None

    def get_children(self):
        return [self.child.root] if self.child is not None else []

    def _restore(self):
        if self.filters is not None and self.filters.live is self.live:
            self.filters.live = self.previous
        self.filters = self.previous = self.live = None

    def _tick_impl(self):
        if not alive_in_farm():
            self.reset()
            return FAILURE
        if self.child is None:
            self.filters = LootFilters()
            # Initialize map identity before installing session additions.
            self.filters.GetLootArray(LOOT_RANGE)
            self.previous = self.filters.live
            self.live = self.previous.copy()
            self.filters.live = self.live
            self.live.enabled = True
            self.filters.set_rarity("gold", True)
            self.filters.set_rarity("gold_coins", True)
            self.live.enabled_dye_colors.update(VALUABLE_DYE_COLORS)
            self.child = seq("Native loot passes",
                *[BT.AddModelToLootWhitelist(model_id)
                  for model_id in sorted(MATERIAL_MODEL_IDS | SPECIAL_LOOT_MODEL_IDS)],
                RoutinesBT.Items.LootItems(distance=LOOT_RANGE, timeout_ms=20_000),
                BT.Wait(500),
                optional("Retry remaining native loot",
                         lambda: Inventory.GetFreeSlotCount() > 0 and bool(self.filters.GetLootArray(LOOT_RANGE)),
                         lambda: RoutinesBT.Items.LootItems(distance=LOOT_RANGE, timeout_ms=20_000)),
                BT.Wait(500),
                select("Check loot completion",
                       condition("Inventory full or no loot", lambda: Inventory.GetFreeSlotCount() <= 0 or not self.filters.HasLoot(LOOT_RANGE)),
                       seq("Uncollected loot", action("Log remaining eligible drops", lambda: log("Native loot pass ended with eligible drops still nearby.", PySystem.Console.MessageType.Warning)),
                           fail("Eligible drops remain"))))
        # Session additions are intentionally per-agent, as model IDs may be
        # shared by other item types. Refresh after CoreLib's map-change clearing.
        for aid in AgentArray.Filter.ByDistance(AgentArray.GetItemArray(), Player.GetXY(), LOOT_RANGE):
            if Agent.IsValid(aid):
                item_id = Agent.GetItemAgentItemID(aid)
                if item_id and Item.Type.IsTome(item_id):
                    self.filters.add_item(aid)
        self.child.blackboard = self.blackboard
        state = self.child.tick()
        if state != RUNNING:
            self.child.reset()
            self.child = None
            self._restore()
        return state

    def reset(self):
        if self.child is not None:
            self.child.reset()
            self.child = None
        self._restore()
        super().reset()


def loot_tree():
    return seq("Settle and collect drops", BT.Wait(LOOT_SETTLE_MS), BehaviorTree(LootScope()))


def finish_run():
    set_upkeep(False)
    if not runtime.run_pending:
        return True
    update_xp_stats()
    runtime.xp_last_run = runtime.xp_total - runtime.xp_run_start
    runtime.run_pending = False
    runtime.xp_tick = None
    if runtime.last_run_succeeded and not runtime.failed_phase:
        runtime.completed_runs += 1
        runtime.xp_completed_total += runtime.xp_last_run
        runtime.xp_completed_count += 1
        log(f"Run {runtime.completed_runs} completed.", PySystem.Console.MessageType.Success)
    else:
        runtime.failed_runs += 1
        log(f"Run failed ({runtime.failed_runs} total failures): {runtime.failed_phase or 'interrupted'}.", PySystem.Console.MessageType.Warning)
    return True


def begin_farm():
    if runtime.run_pending:
        runtime.last_run_succeeded = False
        finish_run()
    if not alive_in_farm():
        # A wipe can restart this named step from the outpost. Skip combat
        # rather than making the core planner retry initialization forever.
        runtime.failed_phase = "Farm initialization outside Drazach"
        runtime.last_run_succeeded = False
        return True
    runtime.run_pending = True
    runtime.xp_previous = None
    runtime.xp_run_start = runtime.xp_total
    update_xp_stats()
    runtime.last_run_succeeded = False
    runtime.failed_phase = ""
    runtime.return_target = 0
    set_upkeep(False)
    return True


def complete_farm():
    runtime.last_run_succeeded = not runtime.failed_phase and alive_in_farm()
    return finish_run()


def travel(map_id):
    return defer(f"Travel to map {map_id}", lambda:
                 succeed("Already in requested outpost") if here(map_id) and Map.IsOutpost()
                 else seq("Travel and verify",
                          RoutinesBT.Map.TravelToOutpost(outpost_id=map_id, log=True, timeout=MAP_LOAD_TIMEOUT_MS),
                          poll("Confirm outpost", lambda: here(map_id) and Map.IsOutpost(), MAP_LOAD_TIMEOUT_MS)))


def safe_pause(reason):
    # RUNNING is deliberate: no next Planner phase or automatic retry.
    def stop(_node):
        if runtime.pause_reason != reason:
            runtime.pause_reason = reason
            if "Merchant Rules" in reason:
                runtime.merchant_status = "Paused - check profile/inventory"
            log(reason, PySystem.Console.MessageType.Error)
            fn = getattr(botting_tree, "Pause", None)
            if callable(fn):
                try:
                    fn(True)
                except Exception:
                    pass
        return RUNNING
    return BehaviorTree(BehaviorTree.ActionNode(name="Pause bot safely", action_fn=stop, aftercast_ms=0))


def recovery_tree():
    def prepare():
        set_upkeep(False)
        if runtime.run_pending:
            runtime.last_run_succeeded = False
            finish_run()
    def resign():
        return seq("Local resign and return",
                   RoutinesBT.Party.Resign(log=True),
                   poll("Wait for local defeat/transition", lambda: Map.IsMapLoading() or Map.IsOutpost() or GLOBAL_CACHE.Party.IsPartyDefeated(), MAP_LOAD_TIMEOUT_MS, 250),
                   optional("Local ReturnToOutpost", lambda: Map.IsExplorable() and GLOBAL_CACHE.Party.IsPartyDefeated(),
                            lambda: action("Return local party", Party.ReturnToOutpost)),
                   RoutinesBT.Map.WaitUntilOnOutpost(timeout_ms=MAP_LOAD_TIMEOUT_MS, log=True),
                   travel(ANJEKAS_SHRINE))
    def fallback():
        if Map.IsMapLoading() or Map.IsOutpost():
            return succeed("Transition already in progress")
        if GLOBAL_CACHE.Party.IsPartyDefeated():
            return action("Return defeated party", Party.ReturnToOutpost)
        if not Agent.IsDead(Player.GetAgentID()):
            return resign()
        return fail("Party is still dead")
    def choose():
        if here(ANJEKAS_SHRINE) and Map.IsOutpost():
            return succeed("Already at Anjeka")
        if Map.IsMapLoading():
            return seq("Wait for transition", poll("Map valid", lambda: Routines.Checks.Map.MapValid() and not Map.IsMapLoading(), MAP_LOAD_TIMEOUT_MS),
                       defer("Recheck current map", choose))
        if not Map.IsExplorable():
            return travel(ANJEKAS_SHRINE)
        return select("Return from explorable",
                      seq("Resign alive", condition("Player alive", lambda: not Agent.IsDead(Player.GetAgentID())),
                          resign()),
                      seq("Party defeat or resign fallback",
                          poll("Defeat, resurrection or outpost", lambda: Map.IsOutpost() or Map.IsMapLoading() or GLOBAL_CACHE.Party.IsPartyDefeated() or not Agent.IsDead(Player.GetAgentID()), MAP_LOAD_TIMEOUT_MS, 250),
                          defer("Return after defeat or shrine revival", fallback),
                          poll("Outpost loaded", lambda: Map.IsOutpost() and not Map.IsMapLoading(), MAP_LOAD_TIMEOUT_MS),
                          travel(ANJEKAS_SHRINE)))
    return seq("Recover to Anjeka", action("Disable upkeep and settle run", prepare), BT.ResetActionQueues(),
               defer("Choose recovery", choose),
               poll("Anjeka confirmed", lambda: here(ANJEKAS_SHRINE) and Map.IsOutpost(), MAP_LOAD_TIMEOUT_MS))


# Merchant Rules integration, adapted from the supplied Shards of Orr BT.
def needs_inventory_management():
    return Inventory.GetFreeSlotCount() < MIN_FREE_SLOTS


def own_email():
    return str(Player.GetAccountEmail() or "").strip()



def local_shared_command(command, key, *, params=(0.0, 0.0, 0.0, 0.0),
                         extra_data=("", "", "", ""), timeout_ms=20_000, poll_interval=100):
    email = own_email()
    if not email:
        return fail("No local account email")
    def valid_ref(node):
        refs = node.blackboard.get(key, [])
        return len(refs) == 1 and str(refs[0][0]) == email and int(refs[0][1]) >= 0
    return seq("Local shared command",
               BTShared.SendCommand(command=command, params=params, extra_data=extra_data,
                                    recipients=[email], include_self=True, refs_blackboard_key=key, log=True),
               BehaviorTree(BehaviorTree.ConditionNode(name="Verify local dispatch reference", condition_fn=valid_ref)),
               BTShared.WaitCommandDispatch(command=command, refs_blackboard_key=key,
                                            timeout_ms=timeout_ms, poll_interval_ms=poll_interval, log=True))


def widget_state(enabled, attempt_key):
    # BottingTree exposes local widget control and a real state query.
    # No broadcast, and verify state before starting Merchant Rules.
    label = ("Enable " if enabled else "Disable ") + MERCHANT_RULES_WIDGET_NAME
    return seq(label,
               action(label, lambda: bool(botting_tree and botting_tree.SetWidgetEnabled(MERCHANT_RULES_WIDGET_NAME, enabled))),
               poll(label + " confirmed", lambda: bool(botting_tree) and botting_tree.IsWidgetEnabled(MERCHANT_RULES_WIDGET_NAME) == enabled, 20_000, 100))


def mark_merchant_started():
    runtime.merchant_cleanup_required = True
    runtime.merchant_retry_safe = True


def execute_merchant(attempt_key):
    def command():
        email = own_email()
        if not email or not (here(MAATU_KEEP) and Map.IsOutpost()):
            return fail("Merchant Rules requires local account in Maatu Keep")
        runtime.merchant_retry_safe = False  # timeout/failed acknowledgement is not safe to duplicate
        request_id = f"dragon_moss_{attempt_key}_{int(now_ms())}"
        log(f"Merchant Rules: executing local profile ({Inventory.GetFreeSlotCount()} free slots).")
        return seq("Execute saved local Merchant Rules profile",
                   local_shared_command(SharedCommandType.MerchantRules,
                       f"dragon_moss_{attempt_key}_merchant_refs",
                       params=(3.0, 0.0, 0.0, 0.0), extra_data=(request_id, "", "0", "0"),
                       timeout_ms=MERCHANT_TIMEOUT_MS, poll_interval=250),
                   action("Merchant Rules dispatch finished", lambda: setattr(runtime, "merchant_retry_safe", True)))
    return defer("Run Merchant Rules", command)


def merchant_cleanup(attempt_key):
    return seq("Disable Merchant Rules after maintenance",
               widget_state(False, attempt_key),
               action("Merchant Rules disabled", lambda: setattr(runtime, "merchant_cleanup_required", False)))


def merchant_attempt(i):
    key = f"attempt_{i}"
    def begin():
        runtime.merchant_status = f"Attempt {i}/{MERCHANT_RETRY_COUNT}"
        mark_merchant_started()
        log(f"Merchant Rules attempt {i}/{MERCHANT_RETRY_COUNT}: {Inventory.GetFreeSlotCount()} free slots.")
    def success():
        runtime.merchant_runs += 1
        runtime.merchant_status = f"Completed ({Inventory.GetFreeSlotCount()} free slots)"
        log(f"Merchant Rules maintenance complete: {Inventory.GetFreeSlotCount()} free slots.", PySystem.Console.MessageType.Success)
    return seq(f"Merchant attempt {i}",
               condition("No unresolved prior Merchant Rules execution",
                         lambda: runtime.merchant_retry_safe and not runtime.merchant_cleanup_required),
               action("Start maintenance attempt", begin),
               select("Run, always attempt widget cleanup",
                      seq("Enable and run", widget_state(True, key + "_enable"), BT.Wait(1000),
                          execute_merchant(key), merchant_cleanup(key + "_success")),
                      seq("Failure cleanup", merchant_cleanup(key + "_failure"), fail("Merchant attempt failed"))),
               BT.Wait(2000),
               condition("At least five inventory slots free", lambda: not needs_inventory_management()),
               action("Record successful maintenance", success))


def inventory_maintenance_tree():
    def check():
        # A manual stop/reset during a dispatch cannot authorize a duplicate.
        if runtime.merchant_cleanup_required or not runtime.merchant_retry_safe:
            return seq("Resolve interrupted maintenance",
                       select("Try disabling Merchant Rules", merchant_cleanup("interrupted"), succeed("Disable could not be confirmed")),
                       safe_pause("Previous Merchant Rules execution was interrupted or not acknowledged; check the widget before restarting the script."))
        if not needs_inventory_management():
            return succeed("Inventory has five or more free slots")
        return select("Inventory maintenance (local account)",
                      seq("Go to merchant outpost and try twice", travel(MAATU_KEEP),
                          select("Two bounded maintenance attempts", merchant_attempt(1), merchant_attempt(2))),
                      safe_pause("Merchant Rules maintenance failed or fewer than five slots remain. Check the profile, widget and inventory."))
    return defer("Inventory maintenance check", check)


# Optional town activities: explicit native BT orchestration, not a town-wide
# AutoInventoryHandler. Only requested root salvage and crafting materials are
# handled here; normal gold items, kits and gold deposits belong to Merchant Rules.
def xunlai_tree():
    return seq("Open Xunlai in Maatu", travel(MAATU_KEEP),
               move("Reach Xunlai", MAATU_XUNLAI_COORD, farm_only=False),
               BT.TargetNearestAndInteract(MAATU_XUNLAI_COORD, target_distance=XUNLAI_INTERACT_TOLERANCE, log=True),
               BT.Wait(500))


def deposit_model(name, model):
    # The native routine re-dispatches while RUNNING. Bound both its lifetime
    # and tick rate, and verify storage actually accepted the items.
    child = RoutinesBT.Items.DepositModelToStorage(model_id=model, aftercast_ms=350)
    def tick_native(node):
        child.blackboard = node.blackboard
        return child.tick()
    return seq(name, BehaviorTree(BehaviorTree.WaitUntilNode(
        name="Bounded native deposit", condition_fn=tick_native,
        throttle_interval_ms=500, timeout_ms=60_000)),
        condition("Deposit verified", lambda: GLOBAL_CACHE.Inventory.GetModelCount(model) == 0))


def withdraw_material(name, model, target):
    def build():
        desired = target()
        return BehaviorTree(BehaviorTree.RepeaterUntilSuccessNode(
            name=name, timeout_ms=15_000,
            child=select("Restock material",
                         condition("Already enough", lambda: GLOBAL_CACHE.Inventory.GetModelCount(model) >= desired),
                         seq("Native restock operation", BT.Wait(500),
                             RoutinesBT.Items.RestockItems(model_id=model, desired_quantity=desired, allow_missing=False))).root))
    return defer(name, build)


class SalvageRoots(BehaviorTree.Node):
    def __init__(self):
        super().__init__(name="Salvage Dragon Roots", node_type="SalvageRoots", node_category="leaf")
        self.child = None
        self.before = None
        self.stalls = 0
        self.next_poll = 0.0
        self.started = None
        self.salvage_key = None

    def get_children(self):
        return [self.child.root] if self.child is not None else []

    def _tick_impl(self):
        t = now_ms()
        if self.started is None:
            self.started = t
        if t - self.started > 240_000:
            return FAILURE
        if self.child is not None:
            self.child.blackboard = self.blackboard
            state = self.child.tick()
            if state == RUNNING:
                return RUNNING
            self.child.reset()
            self.child = None
            if self.salvage_key:
                self.blackboard.pop(self.salvage_key, None)
                self.salvage_key = None
            if state == FAILURE:
                return FAILURE
            self.next_poll = t + 750
            return RUNNING
        if t < self.next_poll:
            return RUNNING
        total = get_total_material_count(DRAGON_ROOT_MODEL_ID)
        if total <= 0:
            return SUCCESS
        if Inventory.GetFirstSalvageKit(use_lesser=False) == 0:
            return FAILURE
        self.stalls = self.stalls + 1 if total == self.before else 0
        if self.stalls >= 5:
            return FAILURE
        self.before = total
        cache = GLOBAL_CACHE.Inventory
        roots = cache.GetAllItemIdsByModelID(DRAGON_ROOT_MODEL_ID)
        if roots and Inventory.GetFreeSlotCount() > 0:
            item_id = int(roots[0])
            self.salvage_key = f"dragon_moss_salvage_{item_id}_{int(t)}"
            self.child = BehaviorTree(RoutinesBT.Items.SalvageItem(
                item_id=item_id, salvage_mode=SalvageMode.LesserCraftingMaterials,
                allow_expert_for_common_materials=True, state_key=self.salvage_key,
                timeout_ms_per_item=3000, aftercast_ms=100))
        elif not roots and Inventory.GetFreeSlotCount() > 0:
            count = min(250, cache.GetModelCountInStorage(DRAGON_ROOT_MODEL_ID))
            self.child = RoutinesBT.Items.RestockItems(DRAGON_ROOT_MODEL_ID, count, allow_missing=False)
        else:
            self.child = deposit_model("Deposit bones for root salvage", BONE_MODEL_ID)
        return RUNNING

    def reset(self):
        if self.child is not None:
            self.child.reset()
            self.child = None
        if self.salvage_key:
            self.blackboard.pop(self.salvage_key, None)
            self.salvage_key = None
        self.before = self.started = None
        self.stalls = 0
        self.next_poll = 0.0
        super().reset()


def dragon_root_salvage_tree():
    def wanted():
        return rotation_settings.auto_salvage_dragon_root_on_town_return and get_total_material_count(DRAGON_ROOT_MODEL_ID) > 0
    return optional("Optional Dragon Root salvage", wanted, lambda:
                    select("Root salvage with non-blocking failure",
                           seq("Salvage roots at Xunlai", action("Root salvage status", lambda: set_crafting_rotation_status("Salvaging Dragon Root")),
                               xunlai_tree(), BehaviorTree(SalvageRoots()),
                               action("Salvage finished", lambda: set_crafting_rotation_status("Idle"))),
                           action("Salvage interrupted", lambda: (log("Dragon Root salvage incomplete; check kits/storage.", PySystem.Console.MessageType.Warning),
                                                                  set_crafting_rotation_status("Idle")))))


def ensure_gold_tree(target):
    def choose():
        amount = target()
        if Inventory.GetGoldOnCharacter() >= amount:
            return succeed("Crafter has enough gold")
        if Inventory.GetGoldOnCharacter() + Inventory.GetGoldInStorage() < amount:
            return fail("Not enough crafting gold")
        return seq("Withdraw required crafting gold",
                   RoutinesBT.Items.EqualizeGold(target_gold=amount, deposit_all=False, log=True),
                   poll("Verify crafting gold", lambda: Inventory.GetGoldOnCharacter() >= amount, 3000))
    return defer("Crafting gold reserve", choose)


def kwat_tree():
    def attempt(i):
        return seq(f"Open Kwat attempt {i}",
                   select("Reach Kwat", move("Move to Kwat", KWAT_NPC_COORD, tolerance=KWAT_CLOSE_ENOUGH_DISTANCE, timeout=KWAT_MOVE_TIMEOUT_MS, farm_only=False), succeed("Try interaction at current position")),
                   select("Interact with Kwat",
                          seq("Interact by position", BT.TargetNearestAndInteract(KWAT_NPC_COORD, target_distance=KWAT_CLOSE_ENOUGH_DISTANCE, log=True),
                              poll("Verify resurrection scroll offer", has_scroll_of_resurrection_offer, 1500)),
                          seq("Interact by name", RoutinesBT.Agents.TargetAgentByName(KWAT_NPC_NAME, log=False),
                              RoutinesBT.Player.InteractTarget(log=True),
                              poll("Verify resurrection scroll offer", has_scroll_of_resurrection_offer, 1500))))
    return seq("Open scroll crafter", travel(EMBARK_BEACH),
               select("Retry Kwat interaction", *(attempt(i) for i in range(1, KWAT_MAX_REACH_ATTEMPTS + 1))))


class CraftBatch(BehaviorTree.Node):
    def __init__(self):
        super().__init__(name="Craft resurrection scrolls", node_type="CraftBatch", node_category="leaf")
        self.maximum = None
        self.count = 0
        self.child = None
        self.next_poll = 0.0

    def get_children(self):
        return [self.child.root] if self.child is not None else []

    def _tick_impl(self):
        t = now_ms()
        if t < self.next_poll:
            return RUNNING
        if self.maximum is None:
            self.maximum = calculate_inventory_scroll_crafting_batch_count()
        if self.child is not None:
            self.child.blackboard = self.blackboard
            state = self.child.tick()
            if state == RUNNING:
                return RUNNING
            self.child.reset()
            self.child = None
            if state == FAILURE:
                return SUCCESS if self.count else FAILURE
            self.count += 1
            log(f"Crafted Resurrection Scroll {self.count}/{self.maximum}.")
            self.next_poll = t + 400
            return RUNNING
        if self.count >= self.maximum or calculate_inventory_scroll_crafting_batch_count() <= 0:
            log(f"Crafted {self.count} Scroll(s) of Resurrection; stop reason: {get_scroll_crafting_stop_reason()}.")
            return SUCCESS if self.count else FAILURE
        before = GLOBAL_CACHE.Inventory.GetModelCount(SCROLL_OF_RESURRECTION_MODEL_ID)
        self.child = seq("Craft and verify one Resurrection Scroll",
                         RoutinesBT.Items.CraftItem(
                             SCROLL_OF_RESURRECTION_MODEL_ID, SCROLL_CRAFT_GOLD_COST,
                             [PLANT_FIBER_MODEL_ID, BONE_MODEL_ID],
                             [SCROLL_CRAFT_FIBER_COST, SCROLL_CRAFT_BONE_COST], aftercast_ms=400),
                         poll("Verify crafted scroll", lambda: GLOBAL_CACHE.Inventory.GetModelCount(SCROLL_OF_RESURRECTION_MODEL_ID) > before, 3000, 100))
        return RUNNING

    def reset(self):
        if self.child is not None:
            self.child.reset()
            self.child = None
        self.maximum = None
        self.count = 0
        self.next_poll = 0.0
        super().reset()


def crafting_rotation_tree():
    def choose():
        if not should_start_crafting_rotation():
            return succeed("Crafting threshold not reached")
        targets = {"count": 0, "fiber": 0, "bones": 0}
        def plan():
            available = min(Inventory.GetGoldOnCharacter() + Inventory.GetGoldInStorage(), MAX_CRAFTING_GOLD_ON_CHARACTER)
            targets["count"], targets["fiber"], targets["bones"] = calculate_balanced_material_withdraw_targets(available)
            return targets["count"] > 0
        def status(message):
            return action(message, lambda: set_crafting_rotation_status(message))
        craft = seq("Crafting rotation",
                    status("Preparing farmer materials"), xunlai_tree(),
                    ensure_gold_tree(lambda: MIN_CRAFTING_GOLD_ON_CHARACTER),
                    action("Calculate balanced crafting batch", plan),
                    ensure_gold_tree(lambda: targets["count"] * SCROLL_CRAFT_GOLD_COST),
                    withdraw_material("Withdraw Fiber", PLANT_FIBER_MODEL_ID, lambda: targets["fiber"]),
                    withdraw_material("Withdraw Bones", BONE_MODEL_ID, lambda: targets["bones"]),
                    condition("Crafting batch available", lambda: calculate_inventory_scroll_crafting_batch_count() > 0),
                    status("Opening scroll crafter"), kwat_tree(), status("Crafting scrolls"),
                    BehaviorTree(CraftBatch()), status("Depositing crafted scrolls"), xunlai_tree(),
                    deposit_model("Deposit Resurrection Scrolls", SCROLL_OF_RESURRECTION_MODEL_ID),
                    travel(ANJEKAS_SHRINE), status("Idle"))
        return select("Craft with recovery",
                      craft,
                      seq("Recover after crafting failure", travel(ANJEKAS_SHRINE), status("Idle"),
                          action("Log recoverable crafting failure", lambda: log("Crafting interrupted; returned to Anjeka.", PySystem.Console.MessageType.Warning))),
                      safe_pause("Crafting failed and return to Anjeka failed."))
    return defer("Crafting rotation check", choose)


def initialize():
    ensure_rotation_settings_loaded()
    runtime.upkeep_enabled = runtime.explicit_cast = runtime.upkeep_cast_active = False
    runtime.pause_reason = ""
    if runtime.run_pending:
        runtime.last_run_succeeded = False
        finish_run()
    current = Player.GetName() or ""
    if current:
        runtime.farmer_character_name = current
    set_crafting_rotation_status("Idle")
    return True


def prepare_tree():
    def check_profession():
        primary, secondary = Agent.GetProfessionNames(Player.GetAgentID())
        if (primary, secondary) != ("Ranger", "Assassin"):
            log(f"Unsupported profession {primary}/{secondary}; expected Ranger/Assassin.", PySystem.Console.MessageType.Error)
            return False
        if runtime.farmer_character_name and normalize_character_name(Player.GetName()) != normalize_character_name(runtime.farmer_character_name):
            return False
        return True
    return select("Prepare farming character",
                  seq("Verify and prepare", condition("Anjeka outpost", lambda: here(ANJEKAS_SHRINE) and Map.IsOutpost()),
                      action("Verify farmer profession", check_profession), BT.SetHardMode(True),
                      BT.LoadSkillbar(SKILL_TEMPLATE)),
                  safe_pause("Farm preparation failed. Check Anjeka, Ranger/Assassin and the skillbar."))


def farm_steps():
    phases = [
        ("Farm 02 - Return anchor", return_anchor_tree),
        ("Farm 03 - Post Return", lambda: move("Post Return", POST_RETURN_COORD)),
        ("Farm 04 - Setup", setup_defenses_tree),
        ("Farm 05 - Approach", lambda: seq("Approach", move("Approach 1", STORM_CHASER_COORD, tolerance=DEFENSE_TRIGGER_TOLERANCE),
                                           move("Approach 2", POST_RETURN_DEFENSE_TRIGGER_COORD, tolerance=DEFENSE_TRIGGER_TOLERANCE))),
        ("Farm 06 - Defenses", activate_defenses_tree),
        ("Farm 07 - Aggro", aggro_tree),
        ("Farm 08 - Haste anchor", lambda: cast_skill("Shadow of Haste", SHADOW_OF_HASTE_SLOT, 8000, 500)),
        ("Farm 09 - Kill position", lambda: move("Kill approach", WINNOWING_COORD, detours=True, kill_approach=True)),
        ("Farm 09b - XP Scroll", xp_scroll_tree),
        ("Farm 10 - Kill", kill_tree),
        ("Farm 11 - Loot", loot_tree),
    ]
    return [("Farm 01 - Initialize", lambda: action("Initialize farm", begin_farm)),
            *((name, lambda name=name, factory=factory: guarded_phase(name, factory)) for name, factory in phases),
            ("Farm 12 - Finalize", lambda: action("Finalize farm", complete_farm))]


def enter_farm_tree():
    return defer("Enter Drazach", lambda: succeed("Already in Drazach") if alive_in_farm()
                 else seq("Enter farm from Anjeka", travel(ANJEKAS_SHRINE),
                          BT.MoveAndExitMap(Vec2f(*OUTPOST_EXIT_COORD), target_map_id=DRAZACH_THICKET)))


def get_execution_steps():
    return [
        ("Initialize", lambda: action("Initialize", initialize)),
        ("Ensure Anjeka", recovery_tree),
        ("Inventory Maintenance", inventory_maintenance_tree),
        ("Dragon Root Salvage", dragon_root_salvage_tree),
        ("Crafting", crafting_rotation_tree),
        ("Inventory Final Check", inventory_maintenance_tree),
        ("Return To Anjeka", lambda: travel(ANJEKAS_SHRINE)),
        ("Prepare Run", prepare_tree),
        ("Travel To Farm", enter_farm_tree),
        *farm_steps(),
        ("Return To Outpost", recovery_tree),
    ]


def ensure_botting_tree():
    global botting_tree
    if botting_tree is None:
        botting_tree = BottingTree.Create(
            BOT_NAME, main_routine=get_execution_steps(), routine_name="Dragon Moss Fiber Loop",
            repeat=True, reset=False, pause_on_combat=False, multi_account=False,
            isolation_enabled=True,
            account_config=BottingTreeAccountConfig(isolation_enabled=True, sync_party_isolation=False),
            auto_loot=False, pause_planner_on_combat=False, pause_planner_on_looting=False,
            configure_fn=lambda tree: tree.Config.ConfigureUpkeep(
                looting_enabled=False, auto_inventory_handler_enabled=False, consumable_upkeeps=[],
                deactivate_widget_list=["HeroAI"], heroai_state_logging=False),
        )
        botting_tree.DisableHeadlessHeroAI()
        botting_tree.DisableLooting()
        botting_tree.SetHeroAIStateLogging(False)
        botting_tree.SetRestoreIsolationOnStop(True)
        botting_tree.AddServiceTree("Dragon Moss Build Upkeep", lambda: BehaviorTree(DefenseService()))
        botting_tree.UI.override_draw_config(draw_settings_content)
        botting_tree.UI.override_draw_help(tooltip)
    return botting_tree


def tooltip():
    from Py4GWCoreLib import ImGui, Color

    title_color = Color(255, 200, 100, 255)

    ImGui.push_font("Regular", 20)
    PyImGui.text_colored("Dragon Moss Fiber Farmer", title_color.to_tuple_normalized())
    ImGui.pop_font()

    PyImGui.spacing()
    PyImGui.separator()
    PyImGui.spacing()

    PyImGui.text("Automated Ranger / Assassin Dragon Moss fiber farm.")
    PyImGui.text("Designed for repeated HM farming with automatic reset and inventory handling.")

    PyImGui.spacing()
    PyImGui.text_colored("Requirements", title_color.to_tuple_normalized())
    PyImGui.bullet_text("Primary / Secondary: Ranger / Assassin (R/A)")
    PyImGui.bullet_text('Quest "A New Escort"')
    PyImGui.bullet_text("Skill template: OgcUcXs5lPPCMkjO7AyKDdCnnDA")
    PyImGui.bullet_text("Designed for Hard Mode")
    PyImGui.bullet_text("Starts from Anjeka's Shrine")
    PyImGui.bullet_text("Requires enough free inventory space")
    PyImGui.bullet_text("Merchant Rules profile configured (maintenance below 5 free slots)")

    PyImGui.spacing()
    PyImGui.text_colored("Features", title_color.to_tuple_normalized())
    PyImGui.bullet_text("Automatic outpost travel and run loop")
    PyImGui.bullet_text("Return anchor detection and cast range handling")
    PyImGui.bullet_text("Automated skill sequence and pathing")
    PyImGui.bullet_text("Kill window and loot phase handling")
    PyImGui.bullet_text("Inventory check before runs")
    PyImGui.bullet_text("Account-local Merchant Rules maintenance in Maatu Keep")
    PyImGui.bullet_text("Merchant Rules handles identify, salvage, sell and deposit according to its profile")
    PyImGui.bullet_text("Native Loot Filters: materials, tomes, dyes, event items, gold items and coins")
    PyImGui.bullet_text("Optional Dragon Root salvage and same-character scroll crafting")

    PyImGui.spacing()
    PyImGui.text_colored("Notes", title_color.to_tuple_normalized())
    PyImGui.bullet_text("Built for unattended farming loops")
    PyImGui.bullet_text("Recovery / reset flow included")
    PyImGui.bullet_text("Loot filters can be extended if needed")
    PyImGui.bullet_text("Crafting uses Scroll of Resurrection batches on the farmer")

    PyImGui.spacing()
    PyImGui.text_colored("Credits", title_color.to_tuple_normalized())
    PyImGui.bullet_text("Developed by XLeek")


def main():
    global initialized

    if not initialized:
        ensure_rotation_settings_loaded()
        ensure_botting_tree()
        initialized = True

    tree = ensure_botting_tree()
    update_xp_stats()
    # The framework may reset the planner before the farm phase gets a tick.
    # Record real deaths here, but never count the normal post-run resign.
    if runtime.run_pending and Map.IsExplorable() and not Map.IsMapLoading() and Agent.IsDead(Player.GetAgentID()):
        runtime.failed_phase = runtime.failed_phase or "Party death"
        runtime.last_run_succeeded = False
        runtime.upkeep_enabled = False
    tree.tick()
    tree.UI.draw_window(icon_path=MODULE_ICON, extra_tabs=[("Statistics", draw_statistics)])


if __name__ == "__main__":
    main()
