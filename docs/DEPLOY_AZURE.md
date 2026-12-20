# Deploying SkillLoop to Azure (free tiers)

These are instructions only. Nothing in this repo creates Azure resources or deploys for you.

Target setup:

| Piece | Azure service | Tier |
|---|---|---|
| Web app (FastAPI + built React frontend) | App Service (Linux, Python) | **F1** (free) |
| Document retrieval | Azure AI Search | **Free** |
| Voice (speech-to-text, text-to-speech) | Azure AI Speech | **F0** (free) |
| Session storage | SQLite file on App Service's persistent `/home` | included |

Claude (Anthropic) and OpenAI embeddings are separate, paid APIs, billed by their own providers.

---

## 0. Prerequisites

- Azure CLI (`az login`), Node 18+ and Python 3.12+ locally.
- An Anthropic API key from the Claude Console (<https://platform.claude.com>).
- Optional: an OpenAI API key (embeddings only, for hybrid search).

Pick names once and reuse them (examples below):

```bash
RG=skillloop-rg
LOC=westus2          # any region that offers all three services
APP=skillloop-<unique-suffix>
SEARCH=skillloop-search-<unique-suffix>
SPEECH=skillloop-speech-<unique-suffix>
```

## 1. Resource group

```bash
az group create --name $RG --location $LOC
```

## 2. Azure AI Search (Free)

```bash
az search service create --name $SEARCH --resource-group $RG --sku free --location $LOC
az search admin-key show --service-name $SEARCH --resource-group $RG --query primaryKey -o tsv
```

- Endpoint: `https://$SEARCH.search.windows.net`
- The app creates its index (`AZURE_SEARCH_INDEX`, default `skillloop-chunks`) on the first upload, with keyword
  fields, a `session_id` filter field, and a 1536-dimension vector field for `text-embedding-3-small`.
- Each subscription gets only one Free search service.

## 3. Azure AI Speech (F0)

```bash
az cognitiveservices account create --name $SPEECH --resource-group $RG \
  --kind SpeechServices --sku F0 --location $LOC --yes
az cognitiveservices account keys list --name $SPEECH --resource-group $RG --query key1 -o tsv
```

`AZURE_SPEECH_REGION` is the region short name (e.g. `westus2`).

## 4. Build the frontend into the backend

The FastAPI app serves the built React app from `backend/web/`.

```bash
cd frontend
npm ci
npm run build          # writes ../backend/web
cd ..
```

## 5. App Service (Linux, F1)

Create the plan and web app:

```bash
az appservice plan create --name ${APP}-plan --resource-group $RG --sku F1 --is-linux --location $LOC
az webapp create --name $APP --resource-group $RG --plan ${APP}-plan --runtime "PYTHON:3.12"
```

Startup command: **one worker**, because the MVP stores sessions in a single SQLite file.

```bash
az webapp config set --name $APP --resource-group $RG \
  --startup-file "gunicorn --workers 1 --worker-class uvicorn.workers.UvicornWorker --timeout 120 --bind=0.0.0.0:8000 app.main:app"
```

App settings. These are server-side only; none reach the browser.

```bash
az webapp config appsettings set --name $APP --resource-group $RG --settings \
  SCM_DO_BUILD_DURING_DEPLOYMENT=true \
  ANTHROPIC_API_KEY="<your-anthropic-key>" \
  ANTHROPIC_MODEL="claude-haiku-5-5" \
  AZURE_SEARCH_ENDPOINT="https://$SEARCH.search.windows.net" \
  AZURE_SEARCH_KEY="<search-admin-key>" \
  AZURE_SEARCH_INDEX="skillloop-chunks" \
  OPENAI_API_KEY="<optional-openai-key>" \
  AZURE_SPEECH_KEY="<speech-key>" \
  AZURE_SPEECH_REGION="$LOC" \
  SQLITE_DB_PATH="/home/data/skillloop.db" \
  APP_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
```

`/home` is App Service's persistent storage. The app creates `/home/data/skillloop.db` only if it doesn't already
exist, and never drops tables on restart.

## 6. Deploy the backend folder (zip deploy)

Deploy the contents of `backend/` (it has `requirements.txt`, `app/` and the built `web/`). Leave out the
virtualenv, tests and caches:

```bash
cd backend
zip -r ../skillloop.zip . -x ".venv/*" "*/__pycache__/*" "tests/*" "evals/*" ".pytest_cache/*"
cd ..
az webapp deploy --name $APP --resource-group $RG --src-path skillloop.zip --type zip
```

Open `https://$APP.azurewebsites.net` and check `/api/health`. It reports which features are active and which
retrieval mode is in use.

## 7. Updating

Rebuild the frontend (step 4), re-zip (step 6) and redeploy. App settings and the SQLite file persist.

**Alternative: deploy from GitHub.** The live app uses this. Connect the repo in the web app's **Deployment Center**
(GitHub, user-assigned identity). Azure commits a workflow that expects the Python app at the repo root, so it
fails the first time. Edit it so the build job builds `frontend/`, runs the backend tests and uploads only
`backend/` (see `.github/workflows/main_skillloop-ja.yml`). After that, every push to `main` deploys, and a
failing test stops the deploy.

---

## Free-tier limitations (check current Azure pricing pages before relying on these)

**App Service F1**
- Shared compute with a daily CPU-minutes quota (about 60 min/day). When it's used up, the app stops until the quota resets.
- About 1 GB memory, no "Always On": the app sleeps when idle, so the first request after a pause is slow (cold start).
- Single instance only. Keep **one** gunicorn worker: SQLite is a single-file database.
- No custom-domain TLS on F1; use the `*.azurewebsites.net` URL.

**Azure AI Search Free**
- One free service per subscription. Small storage (tens of MB) and document/index caps, no SLA, no replicas.
- Fine for a demo with a few short documents per session. Use **Clear session and delete my materials** to free space.

**Azure AI Speech F0**
- Monthly free quotas for speech-to-text audio hours and neural text-to-speech characters, plus low request
  concurrency. When a quota or rate limit is hit, SkillLoop shows a clear message and chat keeps working.

**Costs outside Azure**
- **Claude** usage (questions, follow-ups, feedback) is billed by Anthropic per token. The default
  `claude-haiku-5-5` with `ANTHROPIC_EFFORT=low` keeps it small, with about one call per submitted answer.
- **OpenAI embeddings** (`text-embedding-3-small`) are billed by OpenAI per token, **separately from Claude**.
  They are used when files are uploaded and once per retrieval query. Leave `OPENAI_API_KEY` empty to use
  keyword-only Azure search (the UI labels it as such).

## Troubleshooting

- **App shows "Can't reach the server" / 503:** check the log stream (`az webapp log tail -n $APP -g $RG`).
  A missing build usually means `SCM_DO_BUILD_DURING_DEPLOYMENT` wasn't set before deploying.
- **Unstyled or blank page:** `backend/web` wasn't built before zipping (step 4).
- **Voice errors:** check that `AZURE_SPEECH_REGION` matches the Speech resource's region, and that the site is served over HTTPS (browsers only allow the microphone on secure origins).
