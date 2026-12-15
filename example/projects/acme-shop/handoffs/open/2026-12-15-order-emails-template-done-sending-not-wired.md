---
title: "Order emails: template done, sending not wired"
project: acme-shop
status: open
created: "2026-12-15T17:44:24-03:00"
from: example-laptop
---

## Done
- HTML template for the order confirmation email.
## Failed / dead ends
- Sending from the request handler timed out under load.
## Open
- Move sending to the job queue.
## Next step
- Add an 'order.created' job and call the mailer from it.
