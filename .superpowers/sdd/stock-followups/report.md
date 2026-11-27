# Stock page follow-ups: report
Status: done. Commit: see `git log -1` on feat/stock-page.
Backend: slug_for/slug_candidates (data/yahoo.py), GET /api/stocks/resolve/{slug}, `slug` on summary symbol, related cards, symbol upsert view. 1282 passed, ruff clean.
Frontend: stockPath.ts, route /stocks/:slug (numeric redirects via summary slug, unknown slug notice + Look it up), TickerLink currency prop, GlobalSearch in Shell topbar (desktop sticky bar, phone search IconButton + row), "/" focus, Home search removed. 708 passed x3, build ok.
Concerns: TickerLink falls back to /stocks/<id> (redirects) where payloads lack currency (plan items, scan chips without currency). Venture (.V) only if exchange known client-side. In the global search, clicking a result's name does Buy (StockSearch's secondary rule unchanged).

## Fix round 1
Done: StockSearch `nameAction` (GlobalSearch passes "primary"); GlobalSearch invalidates dashboard/accounts/status/stock on done; canonical slug redirect (lowercase test); phone toggle aria-controls, Escape from anywhere with focus back to toggle; "/" ignored while a modal dialog is open; dead .hdr-search CSS removed. Frontend 713 passed, build ok.
