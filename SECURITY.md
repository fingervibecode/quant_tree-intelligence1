# Security policy

## Scope and design guarantees

- The application **never executes real-money transactions**, never connects to wallets or brokerage accounts,
  and never requests private keys or exchange credentials. Paper trading exists only in the app's database.
- Market-data integrations are **read-only public endpoints**. Optional API keys (Finnhub, Anthropic) are read
  from server-side environment variables and are never sent to the browser or written to logs.
- The browser only receives `NEXT_PUBLIC_API_URL`. Never put secrets in any `NEXT_PUBLIC_*` variable.
- API hardening: strict CORS allow-list (no credentials), per-client rate limiting, request validation,
  security headers, generic 500 responses with an error id (no stack traces), settings whitelist with size limits.
- CI runs `pip-audit`, `npm audit` and a gitleaks secret scan on every push and pull request.

## Reporting a vulnerability

Please open a private security advisory on the repository (GitHub → Security → Advisories → Report a
vulnerability) rather than a public issue. Include steps to reproduce and the affected version/commit.

## Handling secrets

- Copy `.env.example` to `backend/.env` locally. `.env` files are git-ignored.
- In production, set secrets in your host's secret manager (Render/Railway/Fly environment, Vercel project
  settings). Rotate any key that was ever committed, even briefly.
