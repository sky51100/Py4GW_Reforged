"""Fix stale transitory PyItem snapshots in Py4GW's ItemCache.

Run from the root of Py4GW_Reforged. No git operations are performed.
--check validates the patch and simulated regression tests without writing.
"""
from __future__ import annotations

import argparse
import ast
from pathlib import Path
from types import SimpleNamespace
import shutil
import sys

TARGET = Path("Py4GWCoreLib/GlobalCache/ItemCache.py")

OLD_UPDATE = """        # Clean up transitory items that no longer exist
        to_remove = []
        for item_id, item in self.transitory_items.items():
            this_item = PyItem.PyItem(item_id)
            if not this_item:
                to_remove.append(item_id)
            elif item.agent_id == 0:  # Invalid agent ID
                to_remove.append(item_id)
            elif item.agent_item_id == 0:  # Invalid agent item I
                to_remove.append(item_id)

        for item_id in to_remove:
            del self.transitory_items[item_id]"""

NEW_UPDATE = """        # Refresh transitory snapshots and remove invalid ground items.
        # ItemIDs can be reused by the game for entirely different items.
        to_remove = []
        for item_id in self.transitory_items:
            this_item = PyItem.PyItem(item_id)
            if (
                not this_item
                or this_item.item_id != item_id
                or this_item.agent_id == 0
                or this_item.agent_item_id == 0
            ):
                to_remove.append(item_id)
            else:
                self.transitory_items[item_id] = this_item

        for item_id in to_remove:
            del self.transitory_items[item_id]"""

OLD_LOOKUP = """        # Check transitory cache
        item = self.transitory_items.get(item_id)
        if item and item.item_id != 0:
            return item

        # Attempt to create and cache it
        item = PyItem.PyItem(item_id)
        if item.item_id != 0:
            self.transitory_items[item_id] = item
            return item

        return None  # Item not found"""

NEW_LOOKUP = """        # Ground item IDs can be reused between cache updates.
        # Read a fresh snapshot instead of trusting an old transitory entry.
        item = PyItem.PyItem(item_id)
        if item and item.item_id == item_id and item_id > 0:
            self.transitory_items[item_id] = item
            return item

        self.transitory_items.pop(item_id, None)
        return None  # Item not found"""


def equivalent(a: str, b: str) -> bool:
    return [line.rstrip() for line in a.splitlines()] == [
        line.rstrip() for line in b.splitlines()
    ]


def replace_block(src: str, start: str, end: str, old: str, new: str) -> str:
    lines = src.splitlines(keepends=True)
    found = [i for i, line in enumerate(lines) if line.rstrip() == start]
    if len(found) != 1:
        raise ValueError(f"Expected exactly one marker: {start}")
    first = found[0]
    last = next(i for i in range(first + 1, len(lines)) if lines[i].rstrip() == end)
    # Keep untouched spacing and line endings outside the verified block.
    while last > first and not lines[last - 1].strip():
        last -= 1
    current = "".join(lines[first:last])
    if not equivalent(current, old):
        raise ValueError(f"Unexpected source around {start}; no patch applied.")
    newline = "\r\n" if lines[first].endswith("\r\n") else "\n"
    lines[first:last] = [new.replace("\n", newline) + newline]
    return "".join(lines)


def patch(src: str) -> str:
    if NEW_UPDATE.splitlines()[0] in src and NEW_LOOKUP.splitlines()[0] in src:
        return src
    src = replace_block(
        src, OLD_UPDATE.splitlines()[0], "    def add_transitory_item(self, item_id: int):",
        OLD_UPDATE, NEW_UPDATE,
    )
    src = replace_block(
        src, OLD_LOOKUP.splitlines()[0], "class ItemCache:", OLD_LOOKUP, NEW_LOOKUP,
    )
    return src


def regression_tests(source: str) -> None:
    """Isolate RawItemCache and simulate native snapshots; no game required."""
    node = next(n for n in ast.parse(source).body
                if isinstance(n, ast.ClassDef) and n.name == "RawItemCache")
    live: dict[int, SimpleNamespace] = {}

    def item_snapshot(item_id: int):
        item = live.get(item_id)
        if item is None:
            return SimpleNamespace(item_id=0, model_id=0, agent_id=0, agent_item_id=0)
        return SimpleNamespace(**vars(item))

    class Timer:
        def __init__(self, _): pass
        def IsExpired(self): return True
        def Reset(self): pass

    def missing_bag(*_):
        raise RuntimeError("no simulated inventory bag")

    namespace = {
        "PyItem": SimpleNamespace(PyItem=item_snapshot),
        "PyInventory": SimpleNamespace(Bag=missing_bag),
        "ThrottledTimer": Timer,
        "Bag_enum": SimpleNamespace(Backpack=SimpleNamespace(value=1),
                                    Max=SimpleNamespace(value=2)),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<RawItemCache test>", "exec"),
         namespace)
    cache = namespace["RawItemCache"]()

    def register(model_id, agent_id, quantity=1):
        live[270] = SimpleNamespace(item_id=270, model_id=model_id,
                                    agent_id=agent_id, agent_item_id=agent_id,
                                    quantity=quantity)

    register(1874, 194)
    assert cache.get_item_by_id(270).model_id == 1874
    # The exact observed game failure: same ItemID, different model and agent.
    register(22342, 203)
    assert cache.get_item_by_id(270).model_id == 22342, "stale model before update"
    assert cache.transitory_items[270].agent_id == 203
    # Even if the same agent is reused, the current snapshot wins.
    register(22341, 203, quantity=2)
    assert cache.get_item_by_id(270).model_id == 22341
    assert cache.get_item_by_id(270).quantity == 2
    # Periodic refresh must also replace an old snapshot.
    register(22342, 204)
    cache.update()
    assert cache.transitory_items[270].model_id == 22342
    # Removal without waiting for the periodic update.
    del live[270]
    assert cache.get_item_by_id(270) is None
    assert 270 not in cache.transitory_items
    register(1874, 194)
    cache.get_item_by_id(270)
    del live[270]
    cache.update()
    assert 270 not in cache.transitory_items
    # Existing policy: no valid ground agent -> evict from transitory cache.
    register(1874, 194)
    cache.get_item_by_id(270)
    register(1874, 0)
    cache.update()
    assert 270 not in cache.transitory_items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = args.root / TARGET
    try:
        original_bytes = path.read_bytes()
        bom = original_bytes.startswith(b"\xef\xbb\xbf")
        source = original_bytes.decode("utf-8-sig")
        result = patch(source)
        ast.parse(result, filename=str(path))
        regression_tests(result)
        print("Python syntax: OK")
        print("Simulated regression tests: OK (ItemID reuse, refresh, removal)")
        if result == source:
            print("Already patched; no files changed.")
            return 0
        if args.check:
            print("Check only: no files changed.")
            return 0
        backup = path.with_suffix(path.suffix + ".transitory-cache.bak")
        if backup.exists():
            raise FileExistsError(f"Backup already exists: {backup}; no files changed.")
        shutil.copy2(path, backup)
        updated_bytes = (b"\xef\xbb\xbf" if bom else b"") + result.encode("utf-8")
        path.write_bytes(updated_bytes)
        print(f"Patched: {path}")
        print(f"Backup: {backup}")
        print("Validate in game before committing.")
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
