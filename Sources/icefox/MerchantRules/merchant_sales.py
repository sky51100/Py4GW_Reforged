"""Execute admitted ordinary merchant sales against the caller's live inventory and outcome."""

from __future__ import annotations

from collections.abc import Callable
from collections.abc import Container
from collections.abc import Generator
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Protocol

if TYPE_CHECKING:
    from Sources.icefox.MerchantRules.inventory_evidence import InventoryItemInfo
    from Sources.icefox.MerchantRules.planning import PlanResult

type _Steps[T] = Generator[object, None, T]
type _Get[T] = Callable[[], T]
type _Confirmation = tuple[set[int], set[int]]


class MerchantSaleCounts(Protocol):
    completed: int
    timeout_failures: int
    depleted: int
    unavailable: int
    gold_blocked: int


class ManualSaleView(Protocol):
    @property
    def item_id(self) -> int: ...

    @property
    def quantity_to_sell(self) -> int: ...

    @property
    def label(self) -> str: ...


class SplitSlotView(Protocol):
    @property
    def bag_id(self) -> int: ...

    @property
    def slot(self) -> int: ...


class _TargetWait(Protocol):
    def __call__(self, item_id: int, quantity: int, /, *, timeout_ms: int, step_ms: int) -> _Steps[int]: ...


class _Drain(Protocol):
    def __call__(self, queue_name: str, /, *, timeout_ms: int, step_ms: int) -> _Steps[bool]: ...


class _Confirm(Protocol):
    def __call__(self, previous: dict[int, int], /, *, timeout_ms: int, step_ms: int) -> _Steps[_Confirmation]: ...


@dataclass(frozen=True)
class PlannedSaleIO:
    get_stack_quantities: _Get[Callable[[list[int]], dict[int, int]]]
    get_sell_items: _Get[Callable[[list[int]], _Steps[None]]]
    get_confirmation: _Get[Callable[[dict[int, int]], _Steps[_Confirmation]]]
    get_debug: _Get[Callable[[str], None]]
    warn_pending: Callable[[set[int]], None]
    get_value: _Get[Callable[[int], int]] | None = None
    prepare_gold: Callable[[int, bool], _Steps[tuple[bool, bool]]] | None = None


@dataclass(frozen=True)
class OpenSaleIO:
    get_quantity: _Get[Callable[[int], int]]
    get_empty_slot: _Get[Callable[[], SplitSlotView | None]]
    get_move: _Get[Callable[[int, int, int, int], object]]
    get_target_wait: _Get[_TargetWait]
    get_value: _Get[Callable[[int], int]]
    get_sell: _Get[Callable[[int, int], object]]
    get_drain: _Get[_Drain]
    get_confirmation: _Get[_Confirm]
    get_wait: _Get[Callable[[int], _Steps[None]]]
    get_debug: _Get[Callable[[str], None]]
    read_timeout_ms: _Get[int]
    prepare_gold: Callable[[int, bool], _Steps[tuple[bool, bool]]] | None = None


def execute_planned_merchant_sales(
    item_ids: list[int], *, counts: MerchantSaleCounts, io: PlannedSaleIO
) -> _Steps[None]:
    pre_sell_quantities = io.get_stack_quantities()(item_ids)
    sell_item_ids = list(pre_sell_quantities.keys())
    missing_item_count = max(0, len(item_ids) - len(sell_item_ids))
    if missing_item_count > 0:
        counts.depleted += missing_item_count
    if not sell_item_ids:
        io.get_debug()("Merchant sell phase skipped send because planned item ids were no longer in inventory.")
        return

    if io.prepare_gold is not None:
        if io.get_value is None:
            raise ValueError("Gold-protected sales require a live value reader.")
        # Sell one stack at a time so each check sees the previous transaction.
        for item_id in sell_item_ids:
            quantity = io.get_stack_quantities()([item_id]).get(item_id, 0)
            if quantity <= 0:
                counts.depleted += 1
                continue
            value = int(io.get_value()(item_id))
            ready, _ = yield from io.prepare_gold(quantity * value, True)
            if not ready:
                counts.gold_blocked += 1
                continue
            live_quantity = io.get_stack_quantities()([item_id]).get(item_id, 0)
            if live_quantity != quantity or int(io.get_value()(item_id)) != value:
                counts.unavailable += 1
                continue
            yield from io.get_sell_items()([item_id])
            confirmed, pending = yield from io.get_confirmation()({item_id: quantity})
            counts.completed += len(confirmed)
            counts.timeout_failures += len(pending)
            if pending or item_id not in confirmed:
                if pending:
                    io.warn_pending(pending)
                # Do not keep selling with an unconfirmed transaction outstanding.
                return
        return

    yield from io.get_sell_items()(sell_item_ids)
    confirmed_ids, pending_ids = yield from io.get_confirmation()(pre_sell_quantities)
    counts.completed = len(confirmed_ids)
    counts.timeout_failures += len(pending_ids)
    if pending_ids:
        io.warn_pending(pending_ids)
    io.get_debug()(
        f"Merchant sell phase completed: confirmed={len(confirmed_ids)} pending={len(pending_ids)} "
        f"missing_before_send={missing_item_count}"
    )


def execute_open_merchant_sales(
    sales: Sequence[ManualSaleView], *, counts: MerchantSaleCounts, io: OpenSaleIO
) -> _Steps[None]:
    for sale in sales:
        item_id = int(sale.item_id)
        current_quantity = max(0, int(io.get_quantity()(item_id)))
        if current_quantity <= 0:
            counts.depleted += 1
            continue

        requested_quantity = max(0, int(sale.quantity_to_sell))
        if requested_quantity <= 0:
            requested_quantity = current_quantity
        requested_quantity = min(requested_quantity, current_quantity)
        if requested_quantity <= 0:
            counts.depleted += 1
            continue

        if requested_quantity < current_quantity:
            split_destination = io.get_empty_slot()()
            if split_destination is None:
                counts.timeout_failures += 1
                io.get_debug()(
                    f"Manual merchant sale skipped {sale.label}: no empty slot to split {requested_quantity}/{current_quantity}."
                )
                continue
            keep_quantity = current_quantity - requested_quantity
            io.get_move()(
                item_id,
                int(split_destination.bag_id),
                int(split_destination.slot),
                keep_quantity,
            )
            updated_quantity = yield from io.get_target_wait()(
                item_id,
                requested_quantity,
                timeout_ms=io.read_timeout_ms(),
                step_ms=50,
            )
            if int(updated_quantity) != requested_quantity:
                counts.timeout_failures += 1
                io.get_debug()(
                    f"Manual merchant sale split verification failed for {sale.label}: "
                    f"expected {requested_quantity}, observed {updated_quantity}."
                )
                continue
            current_quantity = updated_quantity

        value = max(0, int(io.get_value()(item_id)))
        if io.prepare_gold is not None:
            ready, _ = yield from io.prepare_gold(int(current_quantity) * value, True)
            if not ready:
                counts.gold_blocked += 1
                continue
            if (
                int(io.get_quantity()(item_id)) != int(current_quantity)
                or int(io.get_value()(item_id)) != value
            ):
                counts.unavailable += 1
                continue
        io.get_sell()(item_id, int(current_quantity) * value)
        yield from io.get_drain()("MERCHANT", timeout_ms=io.read_timeout_ms(), step_ms=50)
        confirmed_ids, pending_ids = yield from io.get_confirmation()(
            {item_id: int(current_quantity)},
            timeout_ms=io.read_timeout_ms(),
            step_ms=50,
        )
        if confirmed_ids and not pending_ids:
            counts.completed += 1
        else:
            counts.timeout_failures += 1
            if io.prepare_gold is not None:
                return
        yield from io.get_wait()(40)


class _MutableSale(Protocol):
    @property
    def item_id(self) -> int: ...

    quantity_to_sell: int


class _MakeSale[S](Protocol):
    def __call__(self, *, item_id: int, model_id: int, label: str, quantity_to_sell: int) -> S: ...


class _SelectSale[S](Protocol):
    def __call__(
        self, item_id: int, quantity_to_sell: int = 0, /, *, model_id: int = 0, label: str = ""
    ) -> S | None: ...


@dataclass(frozen=True)
class ManualSaleSelectionIO[S]:
    merchant_type: _Get[str]
    fallback: _Get[Callable[[PlanResult], set[int]]]
    matching: _Get[Callable[[PlanResult], list[int]]]
    debug_filter: _Get[Callable[[PlanResult, list[int], set[int]], None]]
    add_sale: _Get[Callable[[dict[int, S], S | None], None]]
    select_sale: _Get[_SelectSale[S]]
    has_groups: _Get[Callable[[], bool]]
    manual_sell: _Get[bool]
    any_merchant: _Get[bool]
    sell_materials: _Get[bool]
    sell_runes: _Get[bool]
    sell_normal: _Get[bool]
    merchant_types: _Get[set[str]]


def get_manual_merchant_sale_for_item_id[S](
    item_id: int,
    quantity_to_sell: int = 0,
    *,
    model_id: int = 0,
    label: str = "",
    safe_int: _Get[Callable[[object, int], int]],
    item_info: _Get[Callable[[int], InventoryItemInfo | None]],
    model_label: _Get[Callable[[int], str]],
    item_model: _Get[Callable[[int], int]],
    make_sale: _Get[_MakeSale[S]],
) -> S | None:
    safe_item_id = max(0, safe_int()(item_id, 0))
    if safe_item_id <= 0:
        return None
    item = item_info()(safe_item_id)
    if item is not None:
        safe_model_id = int(item.model_id)
        safe_label = str(item.name or "").strip() or model_label()(safe_model_id)
    else:
        safe_model_id = max(0, safe_int()(model_id, 0))
        if safe_model_id <= 0:
            try:
                safe_model_id = max(0, int(item_model()(safe_item_id)))
            except Exception:
                safe_model_id = 0
        safe_label = str(label or "").strip() or model_label()(safe_model_id) or f"Item {safe_item_id}"
    return make_sale()(
        item_id=safe_item_id,
        model_id=safe_model_id,
        label=safe_label,
        quantity_to_sell=max(0, safe_int()(quantity_to_sell, 0)),
    )


def add_manual_merchant_sale[S: _MutableSale](
    sales_by_item_id: dict[int, S],
    sale: S | None,
) -> None:
    if sale is None or int(sale.item_id) <= 0:
        return
    existing = sales_by_item_id.get(int(sale.item_id))
    if existing is None:
        sales_by_item_id[int(sale.item_id)] = sale
        return
    existing_quantity = max(0, int(existing.quantity_to_sell))
    next_quantity = max(0, int(sale.quantity_to_sell))
    existing.quantity_to_sell = (
        0 if existing_quantity <= 0 or next_quantity <= 0 else max(existing_quantity, next_quantity)
    )


def get_manual_material_fallback_merchant_sell_item_ids(
    plan: PlanResult,
    *,
    safe_int: _Get[Callable[[object, int], int]],
    item_info: _Get[Callable[[int], InventoryItemInfo | None]],
    item_model: _Get[Callable[[int], int]],
    merchant_type: _Get[str],
    will_execute: _Get[str],
    materials: _Get[Container[int]],
) -> set[int]:
    fallback_model_ids = {
        int(entry.model_id)
        for entry in plan.entries
        if str(entry.action_type) == "sell"
        and str(entry.merchant_type) == merchant_type()
        and str(entry.state) == will_execute()
        and int(entry.model_id) in materials()
        and "merchant fallback" in str(entry.reason or "").casefold()
    }
    if not fallback_model_ids:
        return set()

    fallback_item_ids: set[int] = set()
    for item_id in plan.merchant_sell_item_ids:
        safe_item_id = max(0, safe_int()(item_id, 0))
        if safe_item_id <= 0:
            continue
        try:
            model_id = int(item_model()(safe_item_id))
        except Exception:
            item = item_info()(safe_item_id)
            model_id = int(item.model_id) if item is not None else 0
        if model_id in fallback_model_ids:
            fallback_item_ids.add(safe_item_id)
    return fallback_item_ids


def get_manual_matching_merchant_sell_item_ids(
    plan: PlanResult,
    *,
    fallback: _Get[Callable[[PlanResult], set[int]]],
) -> list[int]:
    trader_owned_item_ids = {int(sale.item_id) for sale in plan.material_sales if int(sale.item_id) > 0}
    trader_owned_item_ids.update(int(sale.item_id) for sale in plan.rune_trader_sales if int(sale.item_id) > 0)
    trader_owned_item_ids.update(fallback()(plan))
    return [
        int(item_id)
        for item_id in plan.merchant_sell_item_ids
        if int(item_id) > 0 and int(item_id) not in trader_owned_item_ids
    ]


def debug_manual_vendor_sell_filter(
    plan: PlanResult,
    matching_merchant_sell_item_ids: list[int],
    material_fallback_item_ids: set[int],
    *,
    debug: _Get[Callable[[str], None]],
    debug_enabled: _Get[bool],
    any_merchant: _Get[bool],
    sell_materials: _Get[bool],
    sell_runes: _Get[bool],
) -> None:
    if not debug_enabled() or not plan.merchant_sell_item_ids:
        return
    trader_sale_item_ids = {int(sale.item_id) for sale in plan.material_sales if int(sale.item_id) > 0}
    trader_sale_item_ids.update(int(sale.item_id) for sale in plan.rune_trader_sales if int(sale.item_id) > 0)
    trader_sale_item_ids.update(int(item_id) for item_id in material_fallback_item_ids)
    excluded_count = len([item_id for item_id in plan.merchant_sell_item_ids if int(item_id) in trader_sale_item_ids])
    debug()(
        "Manual vendor merchant-sell filter: "
        f"planned={len(plan.merchant_sell_item_ids)} matching={len(matching_merchant_sell_item_ids)} "
        f"trader_owned_or_fallback={excluded_count}"
    )
    if excluded_count <= 0:
        return
    if not any_merchant():
        debug()(
            "Manual vendor skipped trader-targeted merchant fallback item(s) because "
            "'Allow selected sell groups at any regular merchant' is off."
        )
        return
    if material_fallback_item_ids and not sell_materials():
        debug()("Manual vendor skipped material merchant fallback item(s) because the materials fallback group is off.")
    if plan.rune_trader_sales and not sell_runes():
        debug()("Manual vendor skipped rune/insignia merchant fallback item(s) because the rune fallback group is off.")


def select_manual_sales[S](
    plan: PlanResult,
    *,
    io: ManualSaleSelectionIO[S],
) -> dict[int, S]:
    normal_merchant_sales: dict[int, S] = {}
    material_fallback_item_ids = io.fallback()(plan)
    matching_merchant_sell_item_ids = io.matching()(plan)
    io.debug_filter()(
        plan,
        matching_merchant_sell_item_ids,
        material_fallback_item_ids,
    )
    if io.manual_sell() and io.merchant_type() in io.merchant_types():
        for item_id in matching_merchant_sell_item_ids:
            io.add_sale()(
                normal_merchant_sales,
                io.select_sale()(int(item_id)),
            )

    if io.any_merchant() and io.merchant_type() in io.merchant_types() and io.has_groups()():
        if io.sell_normal():
            for item_id in matching_merchant_sell_item_ids:
                io.add_sale()(
                    normal_merchant_sales,
                    io.select_sale()(int(item_id)),
                )
        if io.sell_materials():
            for sale in plan.material_sales:
                io.add_sale()(
                    normal_merchant_sales,
                    io.select_sale()(
                        int(sale.item_id),
                        int(sale.quantity_to_sell),
                        model_id=int(sale.model_id),
                        label=sale.label,
                    ),
                )
            for item_id in material_fallback_item_ids:
                io.add_sale()(
                    normal_merchant_sales,
                    io.select_sale()(int(item_id)),
                )
        if io.sell_runes():
            for sale in plan.rune_trader_sales:
                io.add_sale()(
                    normal_merchant_sales,
                    io.select_sale()(
                        int(sale.item_id),
                        model_id=int(sale.model_id),
                        label=sale.label,
                    ),
                )
    return normal_merchant_sales
