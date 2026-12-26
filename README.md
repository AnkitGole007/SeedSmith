# Seedsmith

Seedsmith changes where structures appear in a Java Edition 1.21.1 seed. You describe the change in plain words. Seedsmith turns it into a datapack. Then it proves every change on a real 1.21.1 server with `/locate`, before you open the world.

Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.

## What you can ask for

Four structures: villages, ancient cities, buried treasure and ocean monuments. For each one you can:

- remove it ("no ocean monuments")
- make it more or less common ("villages twice as common", "monuments 3 times rarer")
- let it start in more biomes ("villages in cherry groves too")
- keep it away from spawn ("no villages within 1000 blocks")

One request can hold several changes, for example "no villages within 1000 blocks, monuments twice as common". Requests for anything else, such as diamonds or strongholds, get a clear "nothing to change" answer.

## Use it (testers)

1. Open https://seedsmith.onrender.com. If nobody used it in the last 15 minutes, the first load takes up to a minute.
2. Enter the access token you were given, your seed and your request. Press **Plan and check**.
3. Download the datapack. Then wait about 2 minutes for the server check. Each change shows pass or fail, and two plots show structure positions in vanilla and with the pack.
4. Create a new world with the same seed. On the world creation screen, choose **More**, then **Data Packs**, and drag the zip in. Or put the zip in `saves/<world>/datapacks` before you open the world for the first time.

Things to know before you use it:

- The changes apply only to chunks generated after the pack loads. Chunks you already explored keep their structures.
- "Keep away from spawn" measures from x 0, z 0. It also makes that structure rarer everywhere. For villages kept 1000 blocks away on seed 12345, about 22% of the vanilla villages remain.
- Each check runs as a public GitHub Actions job. Your seed, your request and the results are visible at https://github.com/AnkitGole007/SeedSmith/actions.
- Java Edition 1.21.1 only. Bedrock and mods are not supported.

## How the check works

The check job downloads the 1.21.1 server jar from Mojang and verifies its SHA1 against Mojang's manifest. It never stores the jar. Then it starts the server twice, once vanilla and once with the pack. In each world it runs `/locate` from x 0, z 0 and from 8 points 1500 blocks away. A change passes when:

- remove: vanilla has the structure, the changed world does not
- add: the changed world has a start that vanilla does not
- respace: the structure sits on a chunk that the new placement grid predicts
- keep away from spawn: no predicted start falls inside the radius, and the server's nearest start lies outside it

The grid prediction copies Minecraft's placement random-number generator. It matched the server on every run so far, for example the vanilla village at chunk (-9, -52) on seed 12345.

## Numbers, with the command behind each

| Claim | Command | Result |
|---|---|---|
| Planner validity | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | 4 runs of 38 prompts on 2026-12-26: 38, 37, 38 and 38 valid (97.4% to 100%), `evals/results.md` |
| Planner match with the expected changes | same | 36 to 37 of 38. Misses: c28 drops an ancient city add, c18 once declined |
| Planner cost | same | 0.0015 to 0.0022 USD for 38 prompts |
| Tests | `pytest -v` | 67 passed |
| Live SPEC example | `POST /changes` with seed 12345, "no villages within 1000 blocks, monuments twice as common" | both changes passed, GitHub run 52008646157 |

## Run locally

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest -v
```

Start the service. It needs an access token. Planning needs `OPENROUTER_API_KEY`, and checks need `GITHUB_TOKEN`.

```powershell
$env:ACCESS_TOKEN = Read-Host -Prompt "Access token"
.venv\Scripts\uvicorn seedsmith.service:app --app-dir src --port 8000
```

Or use Docker:

```powershell
docker build -t seedsmith .
docker run -p 8000:8000 -e ACCESS_TOKEN -e OPENROUTER_API_KEY -e GITHUB_TOKEN seedsmith
```

## API

| Endpoint | Token | Does |
|---|---|---|
| `GET /` | no | the page |
| `GET /healthz` | no | liveness and which keys are set |
| `POST /changes` `{"request": "...", "seed": 12345}` | yes | plan, datapack zip (base64) and a started check |
| `GET /checks/{id}` | yes | queued, running, passed, failed or error, with the verdict when done |

## Guards

| Variable | Effect |
|---|---|
| `ACCESS_TOKEN` | `POST /changes` and `GET /checks` need the header `X-Access-Token` with this value. If it is not set, they return 503 |
| `RATE_LIMIT_PER_MIN` | `POST /changes` calls a minute across all callers. Default 20 |
| `DAILY_BUDGET_USD` | model spend a UTC day before `POST /changes` returns 503. Default 0.50 |

## Deploy

See `deploy/render/README.md`. Render does not redeploy on push. Use **Manual Deploy** after each push.
