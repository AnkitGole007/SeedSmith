"""Judge a server check: compare the vanilla and changed /locate reports against the ChangeSpec.

    python -m seedsmith.verify plan  SPEC                      -> SEED=, STRUCTURES= and BIOME= lines for $GITHUB_ENV
    python -m seedsmith.verify judge SPEC VANILLA CHANGED OUT  -> verdict JSON, exit 1 if any change fails

A change passes when:
    remove   vanilla finds the structure, the changed world does not
    add      the changed world finds it at a place where vanilla has none (a different nearest start)
    respace  the changed world finds it on a chunk the new grid predicts
    clear_radius  no predicted start within the radius, and the server's nearest (from x 0, z 0)
                  is outside it and on the new grid
    spawn_biome   /locate biome from the changed world's spawn is within SPAWN_TOLERANCE blocks
"""
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from seedsmith.spec import STRUCTURES, Add, Change, ChangeSpec, ClearRadius, Remove, Respace, SpawnBiome

MASK48 = (1 << 48) - 1
SPAWN_TOLERANCE = 16  # blocks; one chunk, so a spawn just over a biome edge still counts


class JavaRandom:
    """java.util.Random, which Minecraft's LegacyRandomSource matches for structure placement"""

    def __init__(self, seed: int) -> None:
        self.seed = (seed ^ 0x5DEECE66D) & MASK48

    def next_bits(self, bits: int) -> int:
        self.seed = (self.seed * 0x5DEECE66D + 0xB) & MASK48
        return self.seed >> (48 - bits)

    def next_int(self, bound: int) -> int:
        if bound & -bound == bound:
            return (bound * self.next_bits(31)) >> 31
        while True:
            bits = self.next_bits(31)
            val = bits % bound
            if bits - val + (bound - 1) < 2**31:
                return val


def potential_chunk(seed: int, placement: Dict[str, Any], chunk_x: int, chunk_z: int) -> Tuple[int, int]:
    """RandomSpreadStructurePlacement.getPotentialStructureChunk for the region that holds the chunk"""
    spacing, separation, salt = placement["spacing"], placement["separation"], placement["salt"]
    rx, rz = chunk_x // spacing, chunk_z // spacing  # Python // is floorDiv
    rnd = JavaRandom(rx * 341873128712 + rz * 132897987541 + seed + salt)  # setLargeFeatureWithSalt
    span = spacing - separation
    if placement.get("spread_type") == "triangular":
        ox = (rnd.next_int(span) + rnd.next_int(span)) // 2
        oz = (rnd.next_int(span) + rnd.next_int(span)) // 2
    else:
        ox, oz = rnd.next_int(span), rnd.next_int(span)
    return rx * spacing + ox, rz * spacing + oz


def on_grid(seed: int, placement: Dict[str, Any], result: Dict[str, Any]) -> bool:
    """True if a /locate result sits exactly on a start chunk the placement predicts"""
    off_x, _, off_z = placement.get("locate_offset", [0, 0, 0])
    x, z = result["x"] - off_x, result["z"] - off_z
    if x % 16 or z % 16:
        return False
    return potential_chunk(seed, placement, x // 16, z // 16) == (x // 16, z // 16)


def starts_within(seed: int, placement: Dict[str, Any], radius: int) -> List[Tuple[int, int]]:
    """Predicted start chunks whose locate position is within radius blocks of x 0, z 0"""
    spacing = placement["spacing"]
    off_x, _, off_z = placement.get("locate_offset", [0, 0, 0])
    reach = radius // 16 + 2  # chunks, with a margin for the offset
    regions = range(-reach // spacing - 1, reach // spacing + 1)
    hits = []
    for rx in regions:
        for rz in regions:
            cx, cz = potential_chunk(seed, placement, rx * spacing, rz * spacing)
            if (cx * 16 + off_x) ** 2 + (cz * 16 + off_z) ** 2 <= radius ** 2:
                hits.append((cx, cz))
    return hits


SALT_TRIES = 256  # ponytail: linear search, 3.8 s on this PC for a 4096-block village radius; add a spacing lower bound if Render is too slow


def clear_radius_placement(seed: int, structure: str, radius: int) -> Dict[str, Any]:
    """The smallest grid, from vanilla spacing up, with a salt that puts no start within radius.
    Separation scales with spacing. Deterministic: the same inputs give the same placement."""
    vanilla = STRUCTURES[structure].placement
    spacing0, separation0, salt0 = vanilla["spacing"], vanilla["separation"], vanilla["salt"]
    assert isinstance(spacing0, int) and isinstance(separation0, int) and isinstance(salt0, int)
    for spacing in range(spacing0, 4097):
        separation = min(spacing - 1, round(separation0 * spacing / spacing0))
        for salt in range(salt0, salt0 + SALT_TRIES):
            placement = {**vanilla, "spacing": spacing, "separation": separation, "salt": salt}
            if not starts_within(seed, placement, radius):
                return placement
    raise ValueError(f"no placement keeps {structure} out of {radius} blocks")


def points(report: Dict[str, Any], target: str) -> List[List[int]]:
    """Every distinct start /locate found for the target, from x 0, z 0 and from the probes, for the plot"""
    seen: List[List[int]] = []
    for r in report["results"] + report.get("probes", []):
        if r["structure"] == target and r["found"] and [r["x"], r["z"]] not in seen:
            seen.append([r["x"], r["z"]])
    return seen


def find(report: Dict[str, Any], target: str) -> Optional[Dict[str, Any]]:
    return next((r for r in report["results"] if r["structure"] == target), None)


def judge_spawn(change: SpawnBiome, vanilla: Dict[str, Any], changed: Dict[str, Any]) -> Dict[str, Any]:
    before, after = vanilla.get("biome"), changed.get("biome")
    out: Dict[str, Any] = {"change": change.model_dump(), "vanilla": before, "changed": after,
                           "vanilla_spawn": vanilla.get("spawn"), "changed_spawn": changed.get("spawn")}
    if not before or not before["found"]:
        return {**out, "pass": False, "reason": f"no {change.biome} within /locate range of vanilla spawn"}
    ok = bool(after and after["found"] and after["distance"] <= SPAWN_TOLERANCE)
    if not ok:
        reason = f"spawn is not in {change.biome}"
    elif before["distance"] <= SPAWN_TOLERANCE:
        reason = "spawn is in the biome, but vanilla spawn already was"
    else:
        reason = f"spawn moved {before['distance']} blocks into the biome"
    return {**out, "pass": ok, "reason": reason}


def judge_change(seed: int, change: Change, vanilla: Dict[str, Any], changed: Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(change, SpawnBiome):
        return judge_spawn(change, vanilla, changed)
    s = STRUCTURES[change.structure]
    before, after = find(vanilla, s.locate), find(changed, s.locate)
    out: Dict[str, Any] = {"change": change.model_dump(), "vanilla": before, "changed": after,
                           "points": {"vanilla": points(vanilla, s.locate), "changed": points(changed, s.locate)}}
    if before is None or after is None:
        return {**out, "pass": False, "reason": f"no /locate result for {s.locate}"}
    if isinstance(change, Remove):
        ok = before["found"] and not after["found"]
        reason = "found in vanilla, none after" if ok else "still found, or vanilla had none to remove"
    elif isinstance(change, Add):
        ok = after["found"] and (not before["found"] or (before["x"], before["z"]) != (after["x"], after["z"]))
        reason = "new nearest start that vanilla does not have" if ok else "same nearest start as vanilla"
    elif isinstance(change, ClearRadius):
        placement = clear_radius_placement(seed, change.structure, change.radius)
        dist = math.hypot(after["x"], after["z"]) if after["found"] else None
        predicted_clear = not starts_within(seed, placement, change.radius)
        ok = predicted_clear and (dist is None or (dist > change.radius and on_grid(seed, placement, after)))
        out.update(placement=placement, changed_distance=dist,
                   vanilla_distance=math.hypot(before["x"], before["z"]) if before["found"] else None)
        reason = (f"no predicted start within {change.radius} blocks; nearest found at {dist and round(dist)}"
                  if ok else f"a start within {change.radius} blocks, or found off the new grid")
    else:
        assert isinstance(change, Respace)
        new = {**s.placement, "spacing": change.spacing, "separation": change.separation}
        ok = after["found"] and on_grid(seed, new, after)
        out["changed_on_vanilla_grid"] = after["found"] and on_grid(seed, s.placement, after)
        reason = "found on the new grid" if ok else "not found on the new grid"
    return {**out, "pass": ok, "reason": reason}


def main(argv: List[str]) -> int:
    cmd, spec = argv[0], ChangeSpec.model_validate_json(Path(argv[1]).read_text())
    if cmd == "plan":
        print(f"SEED={spec.seed}")
        print("STRUCTURES=" + ",".join(STRUCTURES[c.structure].locate for c in spec.changes
                                       if not isinstance(c, SpawnBiome)))
        print("BIOME=" + next((c.biome for c in spec.changes if isinstance(c, SpawnBiome)), ""))
        return 0
    vanilla, changed = (json.loads(Path(p).read_text()) for p in argv[2:4])
    results = [judge_change(spec.seed, c, vanilla, changed) for c in spec.changes]
    enabled = any(p.startswith("file/") for p in changed["datapacks_enabled"])
    verdict = {"seed": spec.seed, "pass": enabled and all(r["pass"] for r in results),
               "datapack_enabled": enabled, "changes": results}
    Path(argv[4]).write_text(json.dumps(verdict, indent=2) + "\n")
    print(json.dumps(verdict, indent=2))
    return 0 if verdict["pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
