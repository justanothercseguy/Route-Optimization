# Free deployment: Vercel + Render + Neon

All three have free tiers that are enough for a portfolio demo (check their current
limits before relying on them).

| Part | Where | Free-tier notes |
|---|---|---|
| React web app (`web/`) | **Vercel** | static site, auto-deploys from GitHub |
| API + C++ solver (`Dockerfile`) | **Render** (free web service) | sleeps after ~15 min idle; first request then takes ~30–60 s to wake |
| PostgreSQL | **Neon** (or Supabase) | small free database |

## 1. Database — Neon
1. Sign up at neon.tech → create a project (region: closest to India, e.g. Singapore).
2. Copy the connection string (`postgresql://user:pass@host/db?sslmode=require`).
   The API creates its tables on start-up.

## 2. API — Render
1. Push this repository to GitHub.
2. Render → **New + → Blueprint** → choose the repo (it reads `render.yaml`).
   (Or **New + → Web Service → Docker**, root directory = repo root.)
3. Set environment variables:
   - `DATABASE_URL` = the Neon string
   - `CORS_ORIGINS` = your Vercel URL (add it after step 3; use `*` until then)
4. Deploy. Check `https://<your-api>.onrender.com/health` → `{"ok": true, ...}` and
   `/docs` for the interactive API docs.

## 3. Web — Vercel
1. Vercel → **Add New → Project** → import the repo.
2. **Root Directory:** `web`. Framework: Vite (auto-detected; `vercel.json` included).
3. Environment variable: `VITE_API_URL` = `https://<your-api>.onrender.com`.
4. Deploy, then put the Vercel URL into Render's `CORS_ORIGINS` and redeploy the API.

## Notes
- Render's free instance has limited CPU; keep solver time limits at 1–3 s in the demo.
- If you later want AWS (the original plan): the same Docker image runs on EC2/ECS, and
  `web/dist` can be uploaded to S3 + CloudFront.
- **Street maps:** the API downloads the streets and area names of a city the first time a kitchen
  is there (about a minute) and keeps them in `AREAS_DIR`. Render's free disk is wiped on every
  restart, so to have a city ready at once, copy its folder from `data/areas/` on your laptop into
  `deploy/areas/` and commit it.

## Optional environment variables (API)

| Variable | What it does | Default |
|---|---|---|
| `AMAZON_DIR` | real Amazon routes and their maps for the Compare page: copy `data/amazon/routes` and `data/amazon/maps` here | `/app/deploy/amazon` in Docker |
| `AREAS_DIR` | where downloaded street maps are kept | `data/areas`, `/app/deploy/areas` in Docker |
| `ROAD_GRAPH` | use this one road network file wherever it covers the orders (benchmarks, tests) | not set |
| `OVERPASS_URLS` | map servers to ask, separated by commas | public servers listed in `roads/streetmap.py` |
| `TRAFFIC_PROFILE_FILE` | your own time-of-day multipliers per road class (JSON, same shape as `DEFAULT_PROFILE` in `roads/traffic_profile.py`) | built-in assumed profile, the same for every city |
| `TRAFFIC_PROVIDER` | `tomtom` or `here` for live traffic | off |
| `TOMTOM_API_KEY` / `HERE_API_KEY` | free-tier key for the provider above. Keep it in Render's environment settings, never in the repo | — |

No Google Maps key is needed anywhere.
