# Planner eval results

Each row is one run of `scripts/eval_planner.py`, appended by the script. Validity counts a ChangeSpec or a clean decline. Gold counts outcomes that match the expected changes in the prompt file. The JSON file has every raw reply.

| Run (UTC) | Command | Model | Valid | Gold | Repairs | Latency p50 / p95 (s) | Cost (USD) | File |
|---|---|---|---|---|---|---|---|---|
| 20261226T182516Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl --limit 3` | qwen/qwen4-35b-a3b | 3/3 (100.0%) | 3/3 | 0 | 0.424 / 0.613 | 0.000103 | `results/20261226T182516Z.json` |
| 20261226T182551Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 35/35 (100.0%) | 34/34 | 0 | 0.682 / 1.077 | 0.001209 | `results/20261226T182551Z.json` |
| 20261226T193147Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 38/38 (100.0%) | 37/38 | 0 | 0.74 / 1.411 | 0.002183 | `results/20261226T193147Z.json` |
| 20261226T193231Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 37/38 (97.4%) | 37/38 | 0 | 0.721 / 1.366 | 0.001508 | `results/20261226T193231Z.json` |
| 20261226T203329Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 38/38 (100.0%) | 37/38 | 0 | 0.686 / 1.529 | 0.002077 | `results/20261226T203329Z.json` |
| 20261226T203359Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 38/38 (100.0%) | 36/38 | 0 | 0.765 / 1.135 | 0.001676 | `results/20261226T203359Z.json` |
| 20261226T221615Z | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | qwen/qwen4-35b-a3b | 43/43 (100.0%) | 42/43 | 0 | 1.278 / 2.333 | 0.002204 | `results/20261226T221615Z.json` |
