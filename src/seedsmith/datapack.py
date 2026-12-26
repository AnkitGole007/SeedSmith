"""Build a datapack zip from a ChangeSpec.

    python -m seedsmith.datapack fixtures/specs/remove_villages.json build/pack.zip
"""
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict

from seedsmith.spec import STRUCTURE_SET_ENTRIES, STRUCTURES, Add, ChangeSpec, ClearRadius, Remove, Respace
from seedsmith.verify import clear_radius_placement

# Data pack format for Java Edition 1.21.1. Source: version.json inside the 1.21.1 server jar,
# "pack_version": {"resource": 34, "data": 48}, read 2026-12-26. CI run 51987022828 loaded a
# pack with this value and listed it as enabled.
PACK_FORMAT = 48


def pack_files(spec: ChangeSpec) -> Dict[str, Any]:
    """Path inside the zip -> JSON content"""
    files: Dict[str, Any] = {"pack.mcmeta": {"pack": {
        "pack_format": PACK_FORMAT,
        "description": f"Seedsmith: {len(spec.changes)} structure change(s) for seed {spec.seed}"}}}
    tags = "data/minecraft/tags/worldgen/biome/has_structure"
    for change in spec.changes:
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


def build_zip(spec: ChangeSpec) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in sorted(pack_files(spec).items()):
            # fixed timestamp, so the same spec gives the same bytes
            z.writestr(zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0)), json.dumps(content, indent=2) + "\n")
    return buf.getvalue()


if __name__ == "__main__":
    spec = ChangeSpec.model_validate_json(Path(sys.argv[1]).read_text())
    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_zip(spec))
    print(f"wrote {out} ({out.stat().st_size} bytes)")
