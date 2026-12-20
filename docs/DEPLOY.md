# Free deployment: Vercel + Render + Neon

All three have free tiers that are enough for a portfolio demo (check their current
limits before relying on them). No credit card or Google Maps key is needed.

| Part | Where | Free-tier notes |
|---|---|---|
| React web app (`web/`) | **Vercel** | static site, redeploys on every push |
| API + C++ solver (`Dockerfile`) | **Render** free web service | 512 MB memory; sleeps after ~15 min idle and takes up to a minute to wake; disk is wiped on every restart |
| PostgreSQL | **Neon** (or Supabase) | small free database; also stores downloaded street maps so they survive Render restarts |

## 1. Database: Neon (about 3 minutes)
1. Sign up at neon.tech and create a project. Region: **Asia Pacific (Singapore)**.
2. On the dashboard, copy the connection string. It looks like
   `postgresql://user:password@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
   Keep it private: it is a password.
3. Nothing else to do. The API creates its tables the first time it starts.

## 2. API: Render (about 10 minutes, most of it the first build)
1. Sign up at render.com with your GitHub account.
2. **New + → Blueprint** → pick the `Route-Optimization` repository. Render reads `render.yaml`.
3. It asks for two values:
   - `DATABASE_URL` = the Neon string from step 1
   - `CORS_ORIGINS` = `*` for now (you change it in step 4)
4. Click **Apply**. The first build compiles the C++ solver and takes 5–10 minutes.
5. When it says *Live*, open `https://<your-api>.onrender.com/health`. You should see
   `{"ok": true, ...}`. `https://<your-api>.onrender.com/docs` shows every API call.

## 3. Web app: Vercel (about 3 minutes)
1. Sign up at vercel.com with GitHub → **Add New → Project** → import `Route-Optimization`.
2. **Root Directory:** `web`. Vercel detects Vite (`web/vercel.json` is included).
3. **Environment Variables:** `VITE_API_URL` = `https://<your-api>.onrender.com` (no `/` at the end).
4. Click **Deploy**. You get a link like `https://route-optimization.vercel.app`.

## 4. Lock the API to your site
In Render → your service → **Environment**, change `CORS_ORIGINS` to your Vercel link
(several links: separate them with commas) and save. Render restarts the API by itself.

## What to expect on the free plan
- **First visit after a quiet spell:** the page shows "Waking the planning server" for up to a
  minute, then works normally. Open the site a minute before a demo.
- **A new city's street map** is downloaded the first time a kitchen is placed there (about a
  minute). It is saved in the database, so after a restart it is copied back instead of
  downloaded again. To have a city ready from the very first visit, copy its folder from
  `data/areas/` on your laptop into `deploy/areas/` and commit it.
- **Memory limits:** `MAX_AREA_KM2` (150 km²) and `MAX_GRAPH_NODES` (120,000 road points) keep a
  map small enough for 512 MB. Orders spread wider than that still get routes, using distance
  estimates instead of streets, and the page says so. Raise both on a paid plan.
- **Solver time:** keep the time limit at 1–3 s; the free CPU is slow.
- **Other free hosts:** the same Docker image runs on Fly.io, Railway or Koyeb. If you later want
  AWS (the original plan), it runs on EC2/ECS, and `web/dist` can go on S3 + CloudFront.

## Optional environment variables (API)

| Variable | What it does | Default |
|---|---|---|
| `AMAZON_DIR` | real Amazon routes and their maps for the Compare page: copy `data/amazon/routes` and `data/amazon/maps` here | `/app/deploy/amazon` in Docker |
| `AREAS_DIR` | where downloaded street maps are kept | `data/areas`, `/app/deploy/areas` in Docker |
| `MAX_AREA_KM2` | largest street map the server will download (km²); 0 = no limit | 0, 150 in `render.yaml` |
| `MAX_GRAPH_NODES` | largest road graph the server will keep; 0 = no limit | 0, 120000 in `render.yaml` |
| `ROAD_GRAPH` | use this one road network file wherever it covers the orders (benchmarks, tests) | not set |
| `OVERPASS_URLS` | map servers to ask, separated by commas | public servers listed in `roads/streetmap.py` |
| `TRAFFIC_PROFILE_FILE` | your own time-of-day multipliers per road class (JSON, same shape as `DEFAULT_PROFILE` in `roads/traffic_profile.py`) | built-in assumed profile, the same for every city |
| `TRAFFIC_PROVIDER` | `tomtom` or `here` for live traffic | off |
| `TOMTOM_API_KEY` / `HERE_API_KEY` | free-tier key for the provider above. Keep it in Render's environment settings, never in the repo | — |

No Google Maps key is needed anywhere.
