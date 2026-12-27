# Seedsmith

Seedsmith changes where structures appear in a Java Edition 1.21.1 seed, and it can move world spawn into a biome. You describe the change in plain words. Seedsmith turns it into a datapack and shows the result on a map of your seed. Then it proves every change on a real 1.21.1 server with `/locate`, before you open the world.

Not an official Minecraft product. Not approved by or associated with Mojang or Microsoft.

## What you can ask for

Four structures: villages, ancient cities, buried treasure and ocean monuments. For each one you can:

- remove it ("no ocean monuments")
- make it more or less common ("villages twice as common", "monuments 3 times rarer")
- let it start in more biomes ("villages in cherry groves too")
- keep it away from spawn ("no villages within 1000 blocks")

You can also ask to spawn in a biome ("spawn in a cherry grove"). Any of the 50 surface biomes works. The 3 cave biomes (deep dark, dripstone caves, lush caves) do not.

One request can hold several changes, for example "no villages within 1000 blocks, monuments twice as common". Requests for anything else, such as diamonds or strongholds, get a clear "nothing to change" answer.

## Use it (testers)

1. Open https://seedsmith.onrender.com. If nobody used it in the last 15 minutes, the first load takes up to a minute.
2. Enter your seed. The map shows the original world at once: biomes, villages, ocean monuments and ancient cities. Drag to move, scroll to zoom. A text seed works too. The page shows the number Minecraft makes from it.
3. Enter the access token you were given and your request. Press **Plan and check**. The map switches to **Compare**: red crosses are starts the pack removes, green dots are starts it adds.
4. Wait about 2 minutes for the server check. Each change shows pass or fail. On the map, a ✓ marks each start the server found.
5. Download the datapack. For a spawn request the download appears only when the check passes, because the check finds the spawn point.
6. Create a new world with the same seed, in Minecraft **1.21.1**. On the world creation screen, choose **More**, then **Data Packs**, and drag the zip in. Or put the zip in `saves/<world>/datapacks` before you open the world for the first time.

Things to know before you use it:

- The changes apply only to chunks generated after the pack loads. Chunks you already explored keep their structures.
- "Keep away from spawn" measures from x 0, z 0. It also makes that structure rarer everywhere. For villages kept 1000 blocks away on seed 12345, about 22% of the vanilla villages remain.
- Each check runs as a public GitHub Actions job. Your seed, your request and the results are visible at https://github.com/AnkitGole007/SeedSmith/actions.
- Java Edition 1.21.1 only. Pick release 1.21.1 in your launcher. 1.20.6 expects data pack format 41 and the old `functions` folder name, so a spawn request cannot work there. I have not tested 1.20.6 or newer versions in game. Bedrock and mods are not supported.
- A spawn request moves spawn to the nearest spot of that biome from vanilla spawn. That can be far away: 5928 blocks for wooded badlands on seed 12345. In one singleplayer test (seed 12345, cherry grove) the player landed on the ground, 4.5 blocks from the set point.
- The map is a preview. It computes biomes and structure starts in your browser. A dot means "start in an allowed biome". A few such starts still fail in game. The server check is the proof. Buried treasure is not drawn. For "add" changes on monuments and ancient cities, the map reads one biome point, not the game's full check.

## How the check works

The check job downloads the 1.21.1 server jar from Mojang and verifies its SHA1 against Mojang's manifest. It never stores the jar. Then it starts the server twice, once vanilla and once with the pack. In each world it runs `/locate` from x 0, z 0 and from 8 points 1500 blocks away. A change passes when:

- remove: vanilla has the structure, the changed world does not
- add: the changed world has a start that vanilla does not
- respace: the structure sits on a chunk that the new placement grid predicts
- keep away from spawn: no predicted start falls inside the radius, and the server's nearest start lies outside it
- spawn in a biome: the vanilla run finds the biome with `/locate biome` from world spawn. The pack gets a load function that runs `setworldspawn` there once. In the changed run, `/locate biome` from world spawn must be 16 blocks or less. The pack holds no file from the Minecraft jar.

The grid prediction copies Minecraft's placement random-number generator. It matched the server on every run so far, for example the vanilla village at chunk (-9, -52) on seed 12345.

One thing I learned: `/locate` from one point does not always return the true nearest start. On seed 12345 with the SPEC example pack, `/locate` from x 0, z 0 gave a village 1777 blocks away, while a probe from x 0, z -1500 found one at 592, -1536 (1646 blocks). So the check judges "keep away from spawn" with the predicted grid, and uses `/locate` only to confirm it.

## How the map works

The map runs [cubiomes](https://github.com/Cubitect/cubiomes) (MIT licence, commit e61f905), a C library that reproduces Minecraft's biome generation. The Dockerfile builds it to WebAssembly with Emscripten. Only `cubiomes.wasm`, its JavaScript loader and the cubiomes licence (`/map/cubiomes-LICENSE.txt`) reach the service. Structure starts come from Seedsmith's own copy of the placement code, so a pack's spacing, separation and salt can be any value. cubiomes holds climate tables derived from Minecraft's biome code, so the page sends those to your browser.

## Numbers, with the command behind each

| Claim | Command | Result |
|---|---|---|
| Planner validity | `python scripts/eval_planner.py --prompts evals/change_prompts.jsonl` | run 20261226T221615Z: 43 of 43 valid. Earlier runs of 38 prompts: 37 or 38 valid. All in `evals/results.md` |
| Planner match with the expected changes | same | 42 of 43. Miss: c28 drops an ancient city add. The match does not compare the biome of spawn requests. I read those 5 by hand and all were right |
| Planner cost | same | 0.0022 USD for 43 prompts |
| Tests | `pytest -v` | 87 passed |
| Live SPEC example | the page, seed 12345, "no villages within 1000 blocks, monuments twice as common" | both changes passed, GitHub run 52029851163. The map showed all 29 starts the server found |
| Spawn in a biome | `check.yml` with a spawn spec | seeds 12345, 42 and 8675309 passed (runs 52017244866, 52017248754, 52017252474). Spawn moved 949, 2285 and 357 blocks |
| Map start chunks | `python scripts/compare_map.py build/map/cubiomes.js` (CI job `map`) | 26 of 26 cases equal the Python predictor, run 52028932236 |
| Map against a real server | local 1.21.1 server, seeds 12345, 42, 8675309 | 60 of 60 biome points equal. All 55 structure starts the server found are on the map |
| Map against Chunkbase | Chunkbase, seed 12345, Java 1.21 - 1.21.1 | the 10 villages nearest x 0, z 0 are at the same coordinates |
| Map size | `curl -s https://seedsmith.onrender.com/map/cubiomes.wasm \| wc -c` | 447,810 bytes |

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

Without Docker the page has no map, because only the Dockerfile builds the map files. Or use Docker:

```powershell
docker build -t seedsmith .
docker run -p 8000:8000 -e ACCESS_TOKEN -e OPENROUTER_API_KEY -e GITHUB_TOKEN seedsmith
```

## API

| Endpoint | Token | Does |
|---|---|---|
| `GET /` | no | the page |
| `GET /healthz` | no | liveness and which keys are set |
| `GET /map/...` | no | the map files: `map.js`, `cubiomes.js`, `cubiomes.wasm` and the cubiomes licence |
| `POST /changes` `{"request": "...", "seed": 12345}` | yes | plan, datapack zip (base64, or null for a spawn request), the `map` data and a started check |
| `GET /checks/{id}` | yes | queued, running, passed, failed or error, with the verdict and the pack (`pack_base64`) when done |

## Guards

| Variable | Effect |
|---|---|
| `ACCESS_TOKEN` | `POST /changes` and `GET /checks` need the header `X-Access-Token` with this value. If it is not set, they return 503 |
| `RATE_LIMIT_PER_MIN` | `POST /changes` calls a minute across all callers. Default 20 |
| `DAILY_BUDGET_USD` | model spend a UTC day before `POST /changes` returns 503. Default 0.50 |

## Deploy

See `deploy/render/README.md`. Render does not redeploy on push. Use **Manual Deploy** after each push.
