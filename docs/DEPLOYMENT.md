# Deployment guide

The recommended layout is:

| Part | Where | Why |
|---|---|---|
| Frontend (Next.js) | **Vercel** (or any Node host / the `frontend/Dockerfile`) | Native Next.js hosting, CDN |
| Backend API + scheduler (FastAPI) | **Render** web service (or Railway / Fly.io) from `backend/Dockerfile` | Long-running process; the scheduler lives in the API process |
| Database | **Managed PostgreSQL** (Neon, Render Postgres, Railway Postgres, Supabase) | Persistent; SQLite is for local use only |
| Model bundles | Persistent disk/volume mounted at `/app/data` | Trained models are files (`*.joblib`) |

> Prices and limits change. The figures below were checked in December 2026 and are only a starting point.
> Always confirm on the provider's pricing page before you rely on them.

## 0. Before you deploy (gates)

1. Push to GitHub. CI (`.github/workflows/ci.yml`) runs ruff, mypy, pytest, ESLint, tsc, Vitest, the
   Next.js build, Playwright e2e, pip-audit, npm audit, a gitleaks secret scan and Docker builds.
2. Set your hosts to deploy **only after CI passes**:
   - Vercel: Project → Settings → Git → enable deployment checks (*"Wait for checks"*), and select the CI jobs.
   - Render: Service → Settings → Auto-Deploy → **"After CI Checks Pass"**.
   - Protect `main`: GitHub → Settings → Branches → require the CI status checks and a pull-request review.
     Changes are then merged only after the automated checks pass and someone approves them.

## 1. Database (Neon example)

1. Create a project at neon.com and copy the connection string (`postgresql://…?sslmode=require`).
2. You will set it as `QTI_DATABASE_URL` on the backend. Tables are created automatically on startup.

The free plan is listed at about 100 CU-hours of compute and 1 GB of storage per project. Compute scales to
zero when idle. Storage use is dominated by 5-minute candles (roughly 30–80 MB per crypto asset per 60 days),
which fits the free plan for the default asset list.

## 2. Backend on Render

1. New → **Web Service** → connect the repo → Root directory `backend` → Runtime **Docker**.
2. Instance type: **Starter or higher** (see the limits section). Add a **Persistent Disk** mounted at `/app/data`
   (1 GB is plenty) so trained models survive restarts.
3. Environment variables:
   ```
   QTI_ENV=production
   QTI_DATABASE_URL=<your Postgres URL>
   QTI_CORS_ORIGINS=https://<your-frontend>.vercel.app
   QTI_SCHEDULER_ENABLED=true
   QTI_SEC_USER_AGENT=<AppName contact-email>      # required by SEC for fundamentals
   QTI_FINNHUB_API_KEY=<optional>
   ANTHROPIC_API_KEY=<optional>
   ```
4. Health check path: `/api/health`.
5. After the first deploy, open `https://<backend>/api/docs` and `https://<backend>/api/system`.

**Free-tier caveat (important):** Render's free web services spin down after 15 minutes without inbound
traffic and take about a minute to wake. Their filesystem is ephemeral, and the workspace gets 750 free
instance hours a month. While the service sleeps, the scheduler **does not run**, so no candles, news or
settlements are collected. That leaves gaps in history, and models lose trained bundles unless a disk is attached.
The free tier works for a demo. For continuous data collection, use a paid always-on instance (third-party
sources list Render's Starter at about $7/month per service; check render.com/pricing).

### Alternatives
- **Railway:** New project → Deploy from repo → set root `backend` (Dockerfile detected) → add a Postgres plugin
  and a volume at `/app/data` → set the same variables. Usage-based billing.
- **Fly.io:** `fly launch --dockerfile backend/Dockerfile`, then `fly volumes create qti_data --size 1` and mount
  it at `/app/data`. Set the variables with `fly secrets set KEY=value`. Machines can auto-stop when idle,
  which stops the scheduler. Set `min_machines_running = 1` for continuous collection.

### Scaling notes
- Background jobs take a database lease (`job_leases` table). Running two API replicas never runs the same job
  twice, but every replica still serves HTTP. If you want separate roles, run one replica with
  `QTI_SCHEDULER_ENABLED=true` and the others with `false`.
- The rate limiter is per process. Behind several replicas, enforce limits at the proxy or CDN as well.

## 3. Frontend on Vercel

1. New Project → import the repo → **Root Directory `frontend`** (framework auto-detected).
2. Environment variable (build time, **public**): `NEXT_PUBLIC_API_URL=https://<backend-host>/api`.
3. Deploy. Then set `QTI_CORS_ORIGINS` on the backend to the exact Vercel URL(s) and redeploy the backend.

Vercel's **Hobby plan is for non-commercial personal use only**. Commercial use requires Pro or Enterprise.
If you exceed Hobby usage limits, the affected feature is unavailable until the 30-day window resets.

The frontend can also run anywhere Docker runs:
`docker build --build-arg NEXT_PUBLIC_API_URL=https://<backend>/api -t qti-frontend ./frontend`.

## 4. Everything with Docker Compose (single VM)

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and any optional keys
docker compose up --build -d
```
This runs Postgres, the API (with the scheduler) and the dashboard on one machine, for example a $5–10/month VPS.
Put a TLS-terminating reverse proxy (Caddy, Nginx) in front, and set `NEXT_PUBLIC_API_URL` and
`QTI_CORS_ORIGINS` to the public HTTPS URLs before building.

## 5. Post-deploy checklist

- `GET /api/health` → `{"status":"ok","db":true}`
- Dashboard → **System**: components turn `ok` within a few minutes, and no breakers are `open`.
- The **Markets** tiles show `LIVE` for crypto and `DELAYED` for equities.
- After about 1–3 hours of candle sync (60 days of 5-minute history is backfilled first), **AI Models** shows a trained version.
- Errors appear in **System → Error log** and in the JSON logs on stdout (your host's log viewer).

## 6. Rough monthly cost

| Setup | Approx. cost | Notes |
|---|---|---|
| Demo: Vercel Hobby + Render Free + Neon Free | $0 | Backend sleeps, data gaps, models lost on restart, non-commercial only |
| Continuous research: Vercel Hobby + Render Starter + 1 GB disk + Neon Free | ~$7–10 | Always-on scheduler, persistent models |
| Single VPS with Docker Compose | ~$5–12 | You manage OS updates, TLS and backups |
| Commercial use | add Vercel Pro and paid Postgres | Check each provider's terms |

Optional costs: Anthropic API usage (only with `ANTHROPIC_API_KEY`, capped per cycle by
`QTI_LLM_MAX_SUMMARIES_PER_CYCLE`), and Finnhub (the free tier is enough for the earnings calendar).
