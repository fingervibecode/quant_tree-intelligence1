# QUANT TREE INTELLIGENCE – dashboard

Next.js 15 (App Router) + TypeScript (strict) + Tailwind v4 + Recharts + lightweight-charts.

```bash
npm ci
npm run dev        # http://localhost:3000 (expects the API at NEXT_PUBLIC_API_URL, default http://localhost:8000/api)
npm run lint && npm run typecheck && npm test && npm run build && npm run e2e
```

`npm run smoke` opens every page (desktop and mobile) against a **running** frontend on :3000 and backend on :8000
and lists console errors, failed API calls, error banners and horizontal overflow (set `SHOTS=<dir>` to save
screenshots). It uses live data, so it is a manual check, not part of CI.

See the repository root README for the full project documentation.
