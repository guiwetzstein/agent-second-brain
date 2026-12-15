---
name: db-migrations
description: Database changes ship as numbered SQL migrations in db/migrations, reviewed in the same PR
type: project
project: acme-shop
tags: [database, postgres]
created: 2026-12-15
updated: 2026-12-15
---

Every schema change is a numbered SQL file in db/migrations (0001_init.sql, 0002_orders.sql…), applied in order on deploy.

**Why:** an edited table without a migration drifted staging from production on 2026-04-18.
**How to apply:** add a new migration file; never edit an applied one.
