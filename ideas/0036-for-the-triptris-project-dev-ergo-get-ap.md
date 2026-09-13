---
id: 0036-for-the-triptris-project-dev-ergo-get-ap
dir:
goal:
status: done
attempts: 0
last_error:
created: 2026-06-16T14:18:00
completed: 2026-06-16T14:18:00
order: 36
---
For the triptris project: [Dev ergo] `GET /api/health` reporting credential/catalog mode — Pricing falls back to the built-in catalog when Walmart credentials are absent, and `ANTHROPIC_API_KEY` is required — but nothing tells you which mode you're in until a plan returns generic prices. Add a tiny `GET /api/health` reporting whether the Anthropic key is set and whether Walmart is "live API" vs "catalog," so you can confirm your `.env` took effect before uploading photos.

## History
000045 2026-06-16 14:18 [ok] For the triptris project: [Dev ergo] `GET /api/health` reporting credential/catalog mode — Pricing falls back to the built-in catalog when Walmart credentials are absent, and `ANTHROPIC_API_KEY` is required — but nothing tells you which mode you're in until a plan returns generic prices. Add a tiny `GET /api/health` reporting whether the Anthropic key is set and whether Walmart is "live API" vs "catalog," so you can confirm your `.env` took effect before uploading photos. -> 20260616-141501-for-the-triptris-project-dev-ergo-get-ap
