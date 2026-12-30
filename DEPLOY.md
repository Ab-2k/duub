# Deploying Duub for $0/month (Render Free + Turso SQLite)

No credit card required on either service, and **all games, telemetry, ratings, and rate limits persist forever** in Turso (free hosted SQLite).

## Step 1: Create your free Turso database (2 minutes)
1. Go to https://turso.tech and sign up with GitHub (free tier).
2. Create a database named `duub`.
3. Copy two values from the database page:
   - **`TURSO_DATABASE_URL`** (starts with `libsql://...`)
   - **`TURSO_AUTH_TOKEN`** (generate a Read & Write token)

## Step 2: Push this repo to GitHub
Make sure `.env` and `data/` are NOT committed (already listed in `.gitignore`!).

```powershell
git init
git add .
git commit -m "Initial Duub AI game engine"
# Create an empty repo on GitHub, then:
git remote add origin https://github.com/<your-username>/<your-repo>.git
git branch -M main
git push -u origin main
```

## Step 3: Create a Free Web Service on Render (don't pick Blueprint!)
1. Go to https://dashboard.render.com → **New → Web Service**.
2. Connect your GitHub repo.
3. Choose:
   - **Language / Runtime:** `Docker`
   - **Instance Type:** `Free` ($0/month)
4. Under **Environment Variables**, add:
   - `APP_ENV` = `production`
   - `LLM_PROVIDER` = `gemini`
   - `GEMINI_API_KEY` = your Gemini API key
   - `GEMINI_PROFILER_MODEL` = `gemini-3.5-flash-lite`
   - `GEMINI_GENERATOR_MODEL` = `gemini-3.5-flash-lite`
   - `GEMINI_VERIFIER_MODEL` = `gemini-3.5-flash-lite`
   - `GEMINI_FALLBACK_MODELS` = `gemini-3.1-flash-lite,gemini-flash-lite-latest`
   - `TURSO_DATABASE_URL` = your `libsql://...` URL from Turso
   - `TURSO_AUTH_TOKEN` = your Turso auth token
   - `PLANNER_MODE` = `planner`
   - `IP_HASH_SALT` = any random string (e.g. 24+ random characters)
   - `PUBLIC_BASE_URL` = your Render URL (e.g. `https://duub-game-engine.onrender.com`, no trailing slash)
5. Under **Advanced**, set **Health Check Path** to `/api/health`.
6. Click **Create Web Service**.

## Step 4: Verify live persistence
1. Open `https://<your-app>.onrender.com/api/health` and confirm:
   - `"status": "ok"`
   - `"storage_backend": "turso"`
   - `"llm_key_configured": true`
2. Create a game on the home page, finish it, and rate it 1–5.
3. Trigger a **Manual Deploy** in Render, then re-open the same `/g/<id>` link and `/api/stats`—everything persists in Turso!

*(Note: Render Free sleeps after ~15 minutes of inactivity, so the very first visit after sleep takes ~30–50 seconds to wake up.)*
