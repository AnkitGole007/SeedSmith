import io
import json
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from seedsmith.datapack import PACK_FORMAT, build_zip
from seedsmith.spec import ChangeSpec

SPECS = Path(__file__).resolve().parent.parent / "fixtures" / "specs"


def spec(*changes: dict) -> ChangeSpec:
    return ChangeSpec.model_validate({"seed": 12345, "changes": list(changes)})


def unzip(data: bytes) -> dict:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: json.loads(z.read(n)) for n in z.namelist()}


@pytest.mark.parametrize("bad, match", [
    ({"op": "respace", "structure": "village", "spacing": 8, "separation": 8}, "separation"),
    ({"op": "respace", "structure": "village", "spacing": 8, "separation": 9}, "separation"),
    ({"op": "respace", "structure": "village", "spacing": 0, "separation": 0}, "greater than or equal"),
    ({"op": "add", "structure": "village", "biomes": ["minecraft:nether_wastes"]}, "overworld"),
    ({"op": "add", "structure": "village", "biomes": []}, "at least 1"),
    ({"op": "remove", "structure": "stronghold"}, "village"),
    ({"op": "remove", "structure": "village", "radius": 1000}, "Extra inputs"),
])
def test_invalid_specs_rejected(bad, match):
    with pytest.raises(ValidationError, match=match):
        spec(bad)


def test_one_change_per_structure():
    with pytest.raises(ValidationError, match="repeated"):
        spec({"op": "remove", "structure": "village"},
             {"op": "add", "structure": "village", "biomes": ["minecraft:forest"]})


def test_remove_empties_every_village_tag():
    files = unzip(build_zip(spec({"op": "remove", "structure": "village"})))
    assert files["pack.mcmeta"]["pack"]["pack_format"] == PACK_FORMAT == 48
    tags = {n for n in files if "has_structure" in n}
    assert len(tags) == 5
    assert all(files[t] == {"replace": True, "values": []} for t in tags)


def test_add_extends_one_tag_without_replace():
    files = unzip(build_zip(spec({"op": "add", "structure": "ocean_monument", "biomes": ["minecraft:ocean"]})))
    assert files["data/minecraft/tags/worldgen/biome/has_structure/ocean_monument.json"] == {
        "replace": False, "values": ["minecraft:ocean"]}


def test_respace_keeps_vanilla_salt_and_spread():
    files = unzip(build_zip(spec({"op": "respace", "structure": "ocean_monument", "spacing": 16, "separation": 4})))
    s = files["data/minecraft/worldgen/structure_set/ocean_monuments.json"]
    assert s["placement"] == {"type": "minecraft:random_spread", "salt": 10387313, "separation": 4, "spacing": 16,
                              "spread_type": "triangular"}
    assert s["structures"] == [{"structure": "minecraft:monument", "weight": 1}]


def test_same_spec_same_bytes():
    s = spec({"op": "remove", "structure": "village"})
    assert build_zip(s) == build_zip(s)


@pytest.mark.parametrize("path", sorted(SPECS.glob("*.json")), ids=lambda p: p.name)
def test_fixture_specs_are_valid(path):
    assert unzip(build_zip(ChangeSpec.model_validate_json(path.read_text())))


def test_clear_radius_rejects_buried_treasure():
    with pytest.raises(ValidationError, match="Use remove"):
        spec({"op": "clear_radius", "structure": "buried_treasure", "radius": 500})


def test_clear_radius_writes_a_grid_with_no_start_inside():
    from seedsmith.verify import starts_within
    files = unzip(build_zip(spec({"op": "clear_radius", "structure": "village", "radius": 1000})))
    placement = files["data/minecraft/worldgen/structure_set/villages.json"]["placement"]
    assert placement["spacing"] > 34
    assert starts_within(12345, placement, 1000) == []


SPAWN = {"op": "spawn_biome", "biome": "minecraft:cherry_grove"}


def files(data: bytes) -> dict:
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n).decode() for n in z.namelist()}


@pytest.mark.parametrize("bad, match", [
    ({"op": "spawn_biome", "biome": "minecraft:deep_dark"}, "surface"),
    ({"op": "spawn_biome", "biome": "minecraft:nether_wastes"}, "surface"),
    ({"op": "spawn_biome", "biome": "minecraft:desert", "structure": "village"}, "Extra inputs"),
])
def test_invalid_spawn_rejected(bad, match):
    with pytest.raises(ValidationError, match=match):
        spec(bad)


def test_two_spawn_biomes_rejected():
    with pytest.raises(ValidationError, match="repeated"):
        spec(SPAWN, {"op": "spawn_biome", "biome": "minecraft:desert"})


def test_spawn_without_coordinates_builds_structures_only():
    names = files(build_zip(spec(SPAWN, {"op": "remove", "structure": "village"})))
    assert not any("function" in n for n in names)
    assert any("village_plains" in n for n in names)


def test_spawn_function_sets_spawn_once():
    f = files(build_zip(spec(SPAWN), spawn=(-416, 144, 768)))
    assert json.loads(f["data/minecraft/tags/function/load.json"]) == {"values": ["seedsmith:spawn"]}
    lines = f["data/seedsmith/function/spawn.mcfunction"].splitlines()
    # the setworldspawn line must be guarded by the flag, and the flag set after it
    assert lines == ["scoreboard objectives add seedsmith dummy",
                     "execute unless score #spawn seedsmith matches 1 run setworldspawn -416 144 768",
                     "scoreboard players set #spawn seedsmith 1"]
