from seedsmith.spec import STRUCTURES, ChangeSpec
from seedsmith.verify import JavaRandom, judge_change, on_grid, potential_chunk

VILLAGE = STRUCTURES["village"].placement


def test_java_random_matches_java():
    # new java.util.Random(42).nextInt(10) -> 0, then 3; new Random(0).nextInt(100) -> 60
    r = JavaRandom(42)
    assert [r.next_int(10), r.next_int(10)] == [0, 3]
    assert JavaRandom(0).next_int(100) == 60


def test_predicts_the_village_the_server_found():
    # CI run 51987012792: seed 12345, nearest village at x -144, z -832 (chunk -9, -52)
    assert potential_chunk(12345, VILLAGE, -9, -52) == (-9, -52)
    assert on_grid(12345, VILLAGE, {"x": -144, "z": -832})
    assert not on_grid(12345, VILLAGE, {"x": -160, "z": -832})


def report(found: bool, x: int = 0, z: int = 0, target: str = "#minecraft:village") -> dict:
    return {"results": [{"structure": target, "found": found, "x": x, "z": z}], "datapacks_enabled": []}


def change(**c):
    return ChangeSpec.model_validate({"seed": 12345, "changes": [c]}).changes[0]


def test_remove_passes_only_when_vanilla_had_one():
    rm = change(op="remove", structure="village")
    assert judge_change(12345, rm, report(True, -144, -832), report(False))["pass"]
    assert not judge_change(12345, rm, report(True, -144, -832), report(True, -144, -832))["pass"]
    assert not judge_change(12345, rm, report(False), report(False))["pass"]


def test_add_needs_a_new_nearest_start():
    add = change(op="add", structure="village", biomes=["minecraft:forest"])
    assert judge_change(12345, add, report(True, -144, -832), report(True, 32, 48))["pass"]
    assert not judge_change(12345, add, report(True, -144, -832), report(True, -144, -832))["pass"]


def test_respace_needs_the_new_grid():
    rs = change(op="respace", structure="village", spacing=34, separation=8)  # same grid as vanilla
    assert judge_change(12345, rs, report(True), report(True, -144, -832))["pass"]
    assert not judge_change(12345, rs, report(True), report(True, -160, -832))["pass"]
