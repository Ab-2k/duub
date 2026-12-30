# Deploying Duub to Render Starter (with persistent SQLite & logs)

Why Render Starter?
- Always-on web service with HTTPS at a public URL.
- Attached 1 GB persistent disk mounted at `/var/data` so both `duub.sqlite3` and `app.log` survive restarts and deploys.

## Steps

1. **Push this repo to GitHub** (make sure `.env` and `data/` are gitignored—never commit `GEMINI_API_KEY`).
2. **Create the service from Blueprint**
   - In the Render Dashboard, click **New → Blueprint**.
   - Select your GitHub repository. Render will automatically detect `render.yaml` (`plan: starter`, Docker runtime, `/var/data` disk).
3. **Set the two prompted secrets/URLs**
   - `GEMINI_API_KEY`: your Gemini API key.
   - `PUBLIC_BASE_URL`: your Render URL once assigned (e.g. `https://duub-game-engine.onrender.com`, no trailing slash). You can set a placeholder first and update it right after the first deploy finishes.
4. **Verify deployment**
   - Open `https://<your-app>.onrender.com/api/health` and confirm:
     - `"status": "ok"`
     - `"llm_key_configured": true`
     - `"formats": ["timeline"]`
   - Open the home page, generate a **Space Race** Timeline game, submit your order, and rate it 1–5.
   - Copy the shareable `/g/<id>` link and open it in an incognito window or on your phone.
5. **Verify persistence across deploys**
   - Trigger **Manual Deploy → Deploy latest commit** in Render.
   - Re-open the same `/g/<id>` link and check `/api/stats`—your game, run count, completion, and rating should still be there.
   - In the Render Shell (or SSH), you can inspect `/var/data/app.log` and `/var/data/duub.sqlite3`.
