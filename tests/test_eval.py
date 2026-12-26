import importlib.util
from pathlib import Path

from seedsmith.spec import ChangeSpec

_path = Path(__file__).resolve().parent.parent / "scripts" / "eval_planner.py"
_spec = importlib.util.spec_from_file_location("eval_planner", _path)
assert _spec and _spec.loader
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)


def spec(*changes):
    return ChangeSpec.model_validate({"seed": 1, "changes": list(changes)})


DENSER = {"changes": [{"op": "respace", "structure": "village", "denser": True}]}


def test_gold_respace_direction():
    assert ev.gold_mismatch(spec({"op": "respace", "structure": "village", "spacing": 24, "separation": 6}), DENSER) is None
    assert "wanted denser=True" in ev.gold_mismatch(
        spec({"op": "respace", "structure": "village", "spacing": 48, "separation": 11}), DENSER)


def test_gold_wrong_structure_and_decline():
    assert "changes" in ev.gold_mismatch(spec({"op": "remove", "structure": "ancient_city"}),
                                         {"changes": [{"op": "remove", "structure": "village"}]})
    assert ev.gold_mismatch(None, {"decline": True}) is None
    assert ev.gold_mismatch(spec({"op": "remove", "structure": "village"}), {"decline": True})
    assert ev.gold_mismatch(None, DENSER) == "declined a request it should do"


def test_gold_add_needs_expected_biomes():
    gold = {"changes": [{"op": "add", "structure": "village", "biomes_include": ["minecraft:jungle", "minecraft:swamp"]}]}
    assert "misses" in ev.gold_mismatch(spec({"op": "add", "structure": "village", "biomes": ["minecraft:jungle"]}), gold)
