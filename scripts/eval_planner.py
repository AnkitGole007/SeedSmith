"""Evaluate the planner on a fixed prompt set.

    python scripts/eval_planner.py --prompts evals/change_prompts.jsonl

For each prompt it records:
- valid: the planner returned a ChangeSpec, or declined cleanly (NothingToChange). Any other
  PlannerError counts as invalid.
- gold: the outcome matches the expected one. Same (op, structure) pairs; respace in the right
  direction against vanilla spacing; add includes the expected biomes; decline prompts decline.
  clear_radius needs the same radius. Prompts with "gold": null are not scored.
- latency, tokens and the cost OpenRouter reports.

Each run writes evals/results/<UTC timestamp>.json with every raw reply, and appends one line
with the command and the numbers to evals/results.md.
Pattern copied from RealmWeaver-MADWE scripts/eval_planner.py.
"""
import argparse
import hashlib
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from seedsmith.planner import NothingToChange, Planner, PlannerError  # noqa: E402
from seedsmith.spec import STRUCTURES, ChangeSpec  # noqa: E402

RESULTS = ROOT / "evals" / "results"


def gold_mismatch(spec: Optional[ChangeSpec], gold: Dict[str, Any]) -> Optional[str]:
    """None if the outcome matches the gold, else a short reason"""
    if gold.get("decline"):
        return None if spec is None else "made changes for a request it should decline"
    if spec is None:
        return "declined a request it should do"
    got = {(c.structure, c.op): c for c in spec.changes}
    want = {(g["structure"], g["op"]): g for g in gold["changes"]}
    if set(got) != set(want):
        return f"changes {sorted(got)} != {sorted(want)}"
    for key, g in want.items():
        c = got[key]
        if g["op"] == "respace":
            vanilla = STRUCTURES[g["structure"]].placement["spacing"]
            spacing = getattr(c, "spacing")
            if (spacing < vanilla) != g["denser"] or spacing == vanilla:
                return f"{g['structure']} spacing {spacing} vs vanilla {vanilla}, wanted denser={g['denser']}"
        if g["op"] == "clear_radius" and getattr(c, "radius") != g["radius"]:
            return f"{g['structure']} radius {getattr(c, 'radius')}, wanted {g['radius']}"
        if g["op"] == "add":
            missing = set(g["biomes_include"]) - set(getattr(c, "biomes"))
            if missing:
                return f"{g['structure']} add misses {sorted(missing)}"
    return None


def percentile(values: List[float], q: float) -> Optional[float]:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(q * (len(values) - 1))))] if values else None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--prompts", type=Path, required=True, help="JSONL prompt set")
    parser.add_argument("--model", default=None, help="OpenRouter model id (default: the planner's)")
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--limit", type=int, default=None, help="only the first N prompts")
    args = parser.parse_args(argv)

    text = args.prompts.read_text(encoding="utf-8")
    prompts = [json.loads(line) for line in text.splitlines() if line.strip()][:args.limit]
    planner = Planner(model=args.model)
    rows = []
    for item in prompts:
        row: Dict[str, Any] = {"id": item["id"], "prompt": item["prompt"]}
        try:
            try:
                plan = planner.plan(item["prompt"], seed=args.seed)
                spec: Optional[ChangeSpec] = plan.spec
                row.update(spec=plan.spec.model_dump(), raw=plan.raw, repairs=plan.repairs,
                           token_retries=plan.token_retries,
                           latency_s=plan.latency_s, input_tokens=plan.input_tokens,
                           output_tokens=plan.output_tokens, cost_usd=plan.cost_usd)
            except NothingToChange:
                spec = None
                row.update(declined=True)
            row["valid"] = True
            if item.get("gold") is not None:
                row["gold_error"] = gold_mismatch(spec, item["gold"])
        except PlannerError as e:
            row.update(valid=False, error=str(e))
        rows.append(row)
        status = "INVALID " + row["error"][:80] if not row["valid"] else (
            "ok" if not row.get("gold_error") else "gold miss: " + row["gold_error"][:80])
        print(f"  {item['id']}: {status}", flush=True)

    valid = [r for r in rows if r["valid"]]
    scored = [r for r in valid if "gold_error" in r]
    scored_total = sum(1 for p in prompts if p.get("gold") is not None)
    costs = [r["cost_usd"] for r in valid if r.get("cost_usd") is not None]
    latencies = [r["latency_s"] for r in valid if "latency_s" in r]
    summary = {
        "model": planner.model, "prompts": len(rows), "valid": len(valid),
        "validity": round(len(valid) / len(rows), 3),
        "gold_matches": sum(1 for r in scored if r["gold_error"] is None), "gold_scored": scored_total,
        "gold_misses": {r["id"]: r["gold_error"] for r in scored if r["gold_error"]},
        "invalid": {r["id"]: r["error"] for r in rows if not r["valid"]},
        "repairs": sum(r.get("repairs", 0) for r in valid),
        "token_retries": sum(r.get("token_retries", 0) for r in valid),
        "latency_p50_s": percentile(latencies, 0.5), "latency_p95_s": percentile(latencies, 0.95),
        "cost_total_usd": round(sum(costs), 6) if costs else None,
    }

    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS / f"{stamp}.json"
    out.write_text(json.dumps({"run_at_utc": stamp, "prompt_file": args.prompts.as_posix(),
                               "prompt_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                               "summary": summary, "rows": rows}, indent=2) + "\n", encoding="utf-8")
    command = "python scripts/eval_planner.py " + " ".join(argv if argv is not None else sys.argv[1:])
    with open(ROOT / "evals" / "results.md", "a", encoding="utf-8") as f:
        f.write(f"| {stamp} | `{command}` | {summary['model']} | {summary['valid']}/{summary['prompts']} "
                f"({summary['validity']:.1%}) | {summary['gold_matches']}/{summary['gold_scored']} | "
                f"{summary['repairs']} | {summary['latency_p50_s']} / {summary['latency_p95_s']} | "
                f"{summary['cost_total_usd']} | `results/{out.name}` |\n")
    print(json.dumps(summary, indent=2))
    print(f"\nResults: {out}")
    return 0 if summary["validity"] >= 0.95 else 1


if __name__ == "__main__":
    sys.exit(main())
