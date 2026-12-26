"""Check the map's start chunks (cubiomes WebAssembly, map/wasm.c) against seedsmith.verify.potential_chunk.

    python scripts/compare_map.py path/to/cubiomes.js

For 4 seeds (one negative, to test the 64-bit split), the 4 structures, vanilla and one respaced
placement each, it asks the wasm in Node for every start chunk in a 4096-block square around x 0, z 0
and compares them with the Python predictor. Exit 1 on any difference.
"""
import json
import subprocess  # runs node with a fixed script  # nosec B404
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from seedsmith.spec import STRUCTURES  # noqa: E402
from seedsmith.verify import potential_chunk  # noqa: E402

SEEDS = [12345, 42, 8675309, -4172144997902289642]
RESPACED = {"village": (24, 6), "ancient_city": (17, 6), "buried_treasure": (1, 0), "ocean_monument": (23, 4)}
HALF = 128  # chunks, so 4096 blocks across

NODE = r"""
const Cubiomes = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
Cubiomes().then(m => {
  const max = 70000, out = m._malloc(max * 8);
  const res = cases.map(c => {
    const s = BigInt.asUintN(64, BigInt(c.seed));
    m._map_set_seed(Number(s & 0xffffffffn), Number(s >> 32n));
    const n = m._map_starts(c.spacing, c.separation, c.salt, c.triangular ? 1 : 0, -c.half, -c.half, c.half - 1, c.half - 1, out, max);
    return Array.from(m.HEAP32.subarray(out >> 2, (out >> 2) + 2 * n));
  });
  console.log(JSON.stringify(res));
});
"""


def cases():
    for seed in SEEDS:
        for name, s in STRUCTURES.items():
            for spacing, separation in [(s.placement["spacing"], s.placement["separation"]), RESPACED[name]]:
                if name == "buried_treasure" and spacing == 1 and (seed, name) != (SEEDS[0], name):
                    continue  # one chunk per region: 65,536 starts per case, one seed is enough
                p = {**s.placement, "spacing": spacing, "separation": separation}
                yield {"seed": seed, "name": name, "spacing": spacing, "separation": separation, "salt": p["salt"],
                       "triangular": p.get("spread_type") == "triangular", "half": HALF, "placement": p}


def expected(c) -> list:
    sp = c["spacing"]
    out = []
    regions = range(-HALF // sp, (HALF - 1) // sp + 1)  # Python // floors, like fdiv in map/wasm.c
    for rx in regions:
        for rz in regions:
            out += list(potential_chunk(c["seed"], c["placement"], rx * sp, rz * sp))
    return out


def main(js: str) -> int:
    all_cases = list(cases())
    # seeds as strings: JSON numbers in JavaScript lose precision above 2^53
    payload = json.dumps([{**{k: v for k, v in c.items() if k != "placement"}, "seed": str(c["seed"])} for c in all_cases])
    got = json.loads(subprocess.run(["node", "-e", NODE, str(Path(js).resolve()), payload],  # nosec B603 B607
                                    capture_output=True, text=True, check=True).stdout)
    bad = 0
    for c, g in zip(all_cases, got):
        want = expected(c)
        ok = g == want
        bad += not ok
        print(f"{'ok  ' if ok else 'DIFF'} seed {c['seed']} {c['name']} {c['spacing']}/{c['separation']}: {len(g) // 2} starts")
    print(f"{len(all_cases) - bad} of {len(all_cases)} cases equal")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
