# U09 — booking email redesign: rendered evidence

`rendered/` holds every email as the API builds it after U09, from the sample
data of `python -m app.email_preview` (`FRONTEND_URL=https://app.flowspace.pt`,
so the logo resolves): one `.html` and one `.txt` (the plain-text
alternative) per message. The booking confirmation, its "alterada" variant
and the cancellation are there in Portuguese and English; the other messages
are Portuguese only and show the shared shell. `before-*.html` are the same
two booking emails built by `main` before this change.

The `.webp` files are browser renderings of those HTML files (Chromium,
720 px and 390 px wide, light and `prefers-color-scheme: dark`). They show the
layout; they are not a substitute for a look in real Gmail, Outlook and Apple
Mail, which this change could not be opened in.

To regenerate:

```bash
docker compose exec -e FRONTEND_URL=https://app.flowspace.pt backend python -m app.email_preview /tmp/emails
docker compose cp backend:/tmp/emails ./emails
```
