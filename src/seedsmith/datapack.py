"""Build a datapack zip from a ChangeSpec.

    python -m seedsmith.datapack fixtures/specs/remove_villages.json build/pack.zip
    python -m seedsmith.datapack SPEC build/pack.zip --spawn-from vanilla.json

A spawn_biome change needs coordinates that only the server check can find (/locate biome in the
vanilla run). Without them the pack holds the structure changes only.
"""
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from seedsmith.spec import STRUCTURE_SET_ENTRIES, STRUCTURES, Add, ChangeSpec, ClearRadius, Remove, Respace, SpawnBiome
from seedsmith.verify import clear_radius_placement

# Data pack format for Java Edition 1.21.1. Source: version.json inside the 1.21.1 server jar,
# "pack_version": {"resource": 34, "data": 48}, read 2026-12-26. CI run 51987022828 loaded a
# pack with this value and listed it as enabled.
PACK_FORMAT = 48


def spawn_function(x: int, y: int, z: int) -> str:
    """Runs on every load; the scoreboard flag makes it set spawn only the first time, so a later
    /setworldspawn by the player survives /reload and restarts (local spike, PROGRESS.md 2026-12-26)"""
    return ("scoreboard objectives add seedsmith dummy\n"
            f"execute unless score #spawn seedsmith matches 1 run setworldspawn {x} {y} {z}\n"
            "scoreboard players set #spawn seedsmith 1\n")


def pack_files(spec: ChangeSpec, spawn: Optional[Tuple[int, int, int]] = None) -> Dict[str, Any]:
    """Path inside the zip -> JSON content, or text for .mcfunction files"""
    files: Dict[str, Any] = {"pack.mcmeta": {"pack": {
        "pack_format": PACK_FORMAT,
        "description": f"Seedsmith: {len(spec.changes)} change(s) for seed {spec.seed}"}}}
    tags = "data/minecraft/tags/worldgen/biome/has_structure"
    for change in spec.changes:
        if isinstance(change, SpawnBiome):
            if spawn:
                files["data/minecraft/tags/function/load.json"] = {"values": ["seedsmith:spawn"]}
                files["data/seedsmith/function/spawn.mcfunction"] = spawn_function(*spawn)
            continue
        s = STRUCTURES[change.structure]
        if isinstance(change, Remove):
            for tag in s.biome_tags:
                files[f"{tags}/{tag}.json"] = {"replace": True, "values": []}
        elif isinstance(change, Add):
            files[f"{tags}/{s.add_tag}.json"] = {"replace": False, "values": list(change.biomes)}
        else:
            if isinstance(change, ClearRadius):
                placement = clear_radius_placement(spec.seed, change.structure, change.radius)
            else:
                assert isinstance(change, Respace)
                placement = {**s.placement, "spacing": change.spacing, "separation": change.separation}
            files[f"data/minecraft/worldgen/structure_set/{s.structure_set}.json"] = {
                "placement": placement,
                "structures": [{"structure": e, "weight": 1} for e in STRUCTURE_SET_ENTRIES[change.structure]],
            }
    return files


def map_changes(spec: ChangeSpec, files: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Per changed structure, what the page's map needs: the pack's placement, the added biomes, or remove"""
    out: Dict[str, Dict[str, Any]] = {}
    for c in spec.changes:
        if isinstance(c, SpawnBiome):
            continue
        if isinstance(c, Remove):
            out[c.structure] = {"op": "remove"}
        elif isinstance(c, Add):
            out[c.structure] = {"op": "add", "biomes": list(c.biomes)}
        else:
            path = f"data/minecraft/worldgen/structure_set/{STRUCTURES[c.structure].structure_set}.json"
            out[c.structure] = {"op": c.op, "placement": files[path]["placement"],
                                **({"radius": c.radius} if isinstance(c, ClearRadius) else {})}
    return out


def build_zip(spec: ChangeSpec, spawn: Optional[Tuple[int, int, int]] = None) -> bytes:
    return zip_files(pack_files(spec, spawn))


def zip_files(files: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in sorted(files.items()):
            text = content if isinstance(content, str) else json.dumps(content, indent=2) + "\n"
            # fixed timestamp, so the same spec gives the same bytes
            z.writestr(zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0)), text)
    return buf.getvalue()


def spawn_from(report_path: Path) -> Optional[Tuple[int, int, int]]:
    """Coordinates of the biome the vanilla run found from world spawn, or None"""
    r = json.loads(report_path.read_text()).get("biome")
    if not r or not r["found"]:
        return None
    return r["x"], r["y"] if r.get("y") is not None else 100, r["z"]


if __name__ == "__main__":
    spec = ChangeSpec.model_validate_json(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2])
    spawn = spawn_from(Path(sys.argv[4])) if sys.argv[3:4] == ["--spawn-from"] else None
    if sys.argv[3:4] and spawn is None:
        print("the vanilla run found no such biome, so the pack sets no spawn", file=sys.stderr)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_zip(spec, spawn))
    print(f"wrote {out} ({out.stat().st_size} bytes)")
