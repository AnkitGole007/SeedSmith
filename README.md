# Seedsmith

Seedsmith turns a plain-language request into a Java Edition 1.21.1 worldgen datapack. The datapack changes where structures appear in a seed. A server check in GitHub Actions proves each change with `/locate`.

Status: Milestone 1 (walking skeleton). The service has `GET /healthz` and a token-gated `POST /changes` stub that returns 501.

## Run locally

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest -v
```

Start the service with an access token in the environment:

```powershell
$env:ACCESS_TOKEN = Read-Host -Prompt "Access token"
.venv\Scripts\uvicorn seedsmith.service:app --app-dir src --port 8000
```

Or use Docker:

```powershell
docker build -t seedsmith .
docker run -p 8000:8000 -e ACCESS_TOKEN seedsmith
```

## Guards

| Variable | Effect |
|---|---|
| `ACCESS_TOKEN` | `POST /changes` needs the header `X-Access-Token` with this value. If it is not set, `POST /changes` returns 503 |
| `RATE_LIMIT_PER_MIN` | `POST /changes` calls a minute across all callers. Default 20 |
| `DAILY_BUDGET_USD` | Model spend a UTC day before `POST /changes` returns 503. Default 0.50 |

## Deploy

See `deploy/render/README.md`.
