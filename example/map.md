# Map: which doc owns which topic

Hand-curated routing. `brain ask` scores these lines without opening the docs; a hit jumps
straight to the named section. Reviewed repo docs are the truth; the brain only points at them.
Format: `- topic words → [label](path#heading-slug) — note`, under a `## <project>` heading.

## global
- Brain schema, rules, note format, how agents use the brain → [AGENTS.md](AGENTS.md) — read before changing the brain

## acme-shop
- Payments, Stripe, test keys, checkout → [payments note](projects/acme-shop/notes/payments-provider.md) — in a real brain, point at the repo doc that owns the topic, e.g. `~/code/acme-shop/docs/checkout.md#flow`
