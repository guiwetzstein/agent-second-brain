---
name: payments-provider
description: Payments go through Stripe; tests use Stripe test mode keys from .env.example only
type: project
project: acme-shop
tags: [payments, stripe]
created: 2026-12-15
updated: 2026-12-15
---

Acme Shop takes payments with Stripe. Local and CI runs use Stripe test mode and the test keys named in .env.example; live keys exist only in the hosting provider's secret store.

**Why:** chosen 2026-02-10 over a second provider to keep one webhook flow.
**How to apply:** new payment code targets the Stripe SDK; never put a live key in a file.
