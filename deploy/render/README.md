# Deploy Seedsmith on Render

This guide puts the Seedsmith service on Render's free plan. Render builds the image from the `Dockerfile` in the GitHub repo. It is adapted from the RealmWeaver-MADWE guide. That guide used a Docker Hub image. Here Render builds from the repo, so no image push is needed. The dashboard labels follow Render's documentation from December 2026, and they can differ a little.

## Before you start

You need these things:

1. The public GitHub repo with the code pushed to `main`.
2. A Render account. Sign-in with GitHub works. The free plan needs no payment card.
3. An access token for the service. Generate one in PowerShell:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(24))"
```

Keep the token in a password manager. Never put it in git or in chat.

## Step 1: Create the web service

1. In the Render Dashboard, click **New**, then **Web Service**.
2. Connect the GitHub repo `seedsmith`.
3. Set these values:

| Setting | Value |
|---|---|
| Name | `seedsmith`. If the name is taken, Render adds a suffix to the URL |
| Branch | `main` |
| Language | **Docker** (Render finds the `Dockerfile`) |
| Region | the region nearest to the testers. You cannot change it later |
| Instance Type | **Free** (0.1 CPU, 512 MB) |
| Health Check Path | `/healthz` |

## Step 2: Add the environment variables

| Key | Value |
|---|---|
| `ACCESS_TOKEN` | the token you generated |
| `OPENROUTER_API_KEY` | a key only for this service, with a low credit limit such as $1. The service reads it from Milestone 4 |
| `DAILY_BUDGET_USD` | optional. The default is `0.50` |

Do not add `PORT`. Render sets it to `10000`, and the image reads it.

If `ACCESS_TOKEN` is not set, `POST /changes` returns 503. The service does not run open.

## Step 3: Deploy and check

1. Click **Deploy Web Service**. Wait until the status says **Live**.
2. Copy the service URL from the top of the service page.
3. Run these two checks in PowerShell:

```powershell
curl.exe -s -w "  HTTP %{http_code}`n" https://<service-url>/healthz
```

```powershell
curl.exe -s -X POST -w "  HTTP %{http_code}`n" https://<service-url>/changes
```

The first must give HTTP 200 and `"access_token_required":true`. The second must give HTTP 401.

## If something fails

| Symptom | Cause and fix |
|---|---|
| The first request takes up to about a minute | The free service spins down after 15 minutes idle. It starts again on the next request |
| `503` with "ACCESS_TOKEN is not set" | Add `ACCESS_TOKEN` in step 2, then redeploy |
| `401` | The `X-Access-Token` header does not match `ACCESS_TOKEN` |
| `429` | More than 20 requests in one minute |

## Limits of the free plan

- After 15 minutes without traffic, the service spins down.
- A restart clears the rate-limit and budget counters.
- 750 free instance hours per workspace per month cover one service for the full month.
