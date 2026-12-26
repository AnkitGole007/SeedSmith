import json

from seedsmith.spec import STRUCTURES, ChangeSpec
from seedsmith.verify import (JavaRandom, clear_radius_placement, judge_change, on_grid, points, potential_chunk,
                              starts_within)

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


def test_starts_within_sees_the_vanilla_village():
    assert (-9, -52) in starts_within(12345, VILLAGE, 1000)
    assert (-9, -52) not in starts_within(12345, VILLAGE, 800)


def test_clear_radius_placement_clears_and_is_stable():
    p = clear_radius_placement(12345, "village", 1000)
    assert starts_within(12345, p, 1000) == []
    assert p == clear_radius_placement(12345, "village", 1000)
    assert clear_radius_placement(12345, "village", 300) == VILLAGE  # vanilla grid is already clear


def test_judge_clear_radius():
    clear = change(op="clear_radius", structure="village", radius=1000)
    p = clear_radius_placement(12345, "village", 1000)
    # a start the new grid predicts, outside the radius
    far = next((cx * 16, cz * 16) for cx, cz in [potential_chunk(12345, p, rx * p["spacing"], 0)
                                                  for rx in range(1, 10)] if (cx * 16) ** 2 + (cz * 16) ** 2 > 1000 ** 2)
    assert judge_change(12345, clear, report(True, -144, -832), report(True, *far))["pass"]
    assert not judge_change(12345, clear, report(True, -144, -832), report(True, -144, -832))["pass"]



def test_points_merges_origin_and_probes_without_repeats():
    rep = {"results": [{"structure": "#minecraft:village", "found": True, "x": 1, "z": 2}],
           "probes": [{"structure": "#minecraft:village", "found": True, "x": 1, "z": 2, "from": [9, 9]},
                      {"structure": "#minecraft:village", "found": True, "x": 5, "z": 6, "from": [9, 9]},
                      {"structure": "#minecraft:village", "found": False, "from": [0, 9]},
                      {"structure": "minecraft:monument", "found": True, "x": 7, "z": 7, "from": [9, 9]}]}
    assert points(rep, "#minecraft:village") == [[1, 2], [5, 6]]


def biome_report(found: bool, distance: int = 0) -> dict:
    return {"results": [], "datapacks_enabled": [], "spawn": [0, 64, 0],
            "biome": {"structure": "minecraft:cherry_grove", "found": found, "x": -416, "y": 144, "z": 768,
                      "distance": distance}}


def test_judge_spawn_biome():
    c = change(op="spawn_biome", biome="minecraft:cherry_grove")
    moved = judge_change(12345, c, biome_report(True, 949), biome_report(True, 0))
    assert moved["pass"] and "949" in moved["reason"]
    assert not judge_change(12345, c, biome_report(True, 949), biome_report(True, 949))["pass"]
    assert not judge_change(12345, c, biome_report(True, 949), biome_report(True, 17))["pass"]
    assert judge_change(12345, c, biome_report(True, 949), biome_report(True, 16))["pass"]
    assert not judge_change(12345, c, biome_report(False), biome_report(False))["pass"]
    already = judge_change(12345, c, biome_report(True, 0), biome_report(True, 0))
    assert already["pass"] and "already" in already["reason"]


def test_plan_lines_for_a_spawn_spec(tmp_path, capsys):
    from seedsmith.verify import main
    f = tmp_path / "spec.json"
    f.write_text(json.dumps({"seed": 1, "changes": [{"op": "spawn_biome", "biome": "minecraft:desert"},
                                                    {"op": "remove", "structure": "village"}]}))
    assert main(["plan", str(f)]) == 0
    assert capsys.readouterr().out.splitlines() == ["SEED=1", "STRUCTURES=#minecraft:village", "BIOME=minecraft:desert"]
