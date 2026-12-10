# FlowSpace — Space Rental Platform

> Formerly EspaçoHora: the product was renamed FlowSpace on 2026-09-22 (W02) to match the marketing site and `geral@flowspace.pt`. Internal identifiers (repo, package, database, env var and Compose service names) keep their old names on purpose.

> **Early proof of concept.** Hourly checkout, prepaid packs, admin tools and local email/access-code flows are implemented. The product is not production-ready: payment recovery, durable notifications/access and other outcome gates remain open. See [roadmap.md](roadmap.md) for the agreed outcome order and [TODO.md](TODO.md) for executable tasks; roadmap delivery has resumed with customer enrollment (C01).

> **New here?** [docs/how-it-works.md](docs/how-it-works.md) is a plain-language tour of what the app does and its main flows (booking, packs, payments, cancellations, emails, the admin panel).

## Stack
- **Frontend**: Next.js 14 (App Router) + TypeScript + Tailwind CSS + NextAuth.js
- **Backend**: FastAPI (Python) + SQLAlchemy async + PostgreSQL
- **Auth**: Self-hosted — FastAPI issues JWTs after email/password verification (Argon2id password hashing). NextAuth manages the session cookie. No external auth service.
- **Smart locks**: One PIN per customer on the space's lock (Nuki), issued on first confirmed booking; stub by default

## Setup

### 1. Create your `.env`
```bash
cp .env.example .env
# Generate strong secrets:
python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))" >> .env
python -c "import secrets; print('NEXTAUTH_SECRET=' + secrets.token_urlsafe(48))" >> .env
# Then delete the placeholder lines in .env so the generated ones win.
```

For local dev you can also just keep the placeholder values from `.env.example` — they work fine, just don't use them in production.

### 2. Run with Docker
```bash
docker compose up --build -V
```

`-V` (`--renew-anon-volumes`) is part of the command because the frontend's
`node_modules` live in an anonymous volume that a plain `up --build` keeps, so
after a dependency change the container would otherwise still run the old
packages.

- Frontend: http://localhost:3000
- Backend API, as the browser uses it: http://localhost:3000/backend/api/v1
  (Next.js proxies `/backend/*` to the backend container, TODO.md D20 — the
  browser never needs port 8000)
- Backend API, direct: http://localhost:8000 — still published for tools,
  the test suites and the API docs at http://localhost:8000/docs

The proxy forwards to the origin of `INTERNAL_API_URL`. In the dev image that
is read at start-up; the production image (`frontend/Dockerfile` target
`runner`, what the e2e stack runs) fixes it at build time, because Next
compiles `rewrites()` into the build — its build arg `INTERNAL_API_URL`
defaults to the Compose service name, so nothing is passed here, and a
deployment with another backend address builds with its own.

No external accounts needed. The backend container runs `alembic upgrade head`
before starting uvicorn, so the schema is built and up to date on first boot —
there is no separate migration step to remember.

### 3. Seed demo data
```bash
docker-compose exec backend python -m app.seed
```
Creates: 1 space (Espaço Calmo — R. 12 de Julho de 1997 5, Loja 1, 2745-841 Queluz, with map coordinates), 3 rooms at €11/h, 2 packages, and a demo admin user. Re-running it is safe: it never duplicates, and it moves a demo space seeded before it had a real location to the current address.

**Demo login:** `admin@demo.com` / `admin123`

### 4. Register your own user
Visit http://localhost:3000/sign-up — any email works locally; the password
needs 10–128 characters and must not be a common one nor contain the part
of the email before the `@` (B66, NIST SP 800-63B: length and blocklists,
no composition rules).

To promote an existing user to admin (owner by default):
```bash
docker-compose exec backend python -m app.promote_admin YOUR_EMAIL
```
This adds `YOUR_EMAIL` as `owner` of the seeded demo org (slug `demo-space`). Pass `--role admin` for a non-owner admin, or `--org-slug` to target a different org. Unlike hand-written SQL, an unknown email or org slug fails loudly with a non-zero exit instead of silently doing nothing.

Then re-login — the Admin link will appear in the navbar.

---

## Access from another device

The stack is **one URL**: the browser reaches the API through the frontend's
own origin (`/backend/*` is proxied by Next.js to the backend container,
TODO.md D20), so a phone needs only the frontend's address — no second port,
no CORS. Two browser-facing values are bound to that address, the NextAuth
session cookie (`NEXTAUTH_URL`) and every URL the API builds for a browser —
email links, photo URLs, the stub Checkout page (`FRONTEND_URL`). Both come
from one line in a second env file layered on `.env`:

```bash
# .env.remote — git-ignored; .env.remote.example is the template
WEB=http://192.168.1.42:3000   # the public URL that reaches port 3000
```

and the stack is started with both files (later files win):

```bash
docker compose --env-file .env --env-file .env.remote up -d -V
```

`scripts/remote-up.sh` writes `.env.remote` from the example and runs that
command. It never edits `.env` (and refuses to run without one); `--dry-run`
prints the file it would write, and the compose command, and leaves Docker
alone. **Which build testers get (B63):** `ngrok` mode starts the
**production build** — `docker-compose.yml` through the
`docker-compose.share.yml` overlay (the production build targets, built
locally, `next start`, no source mounts; the dev database and seed,
`APP_ENV=development`) — so Next's dev overlay
never turns an error thrown by a phone's browser extension into a
full-screen error page; `lan` mode keeps the dev stack (hot reload).
`--prod` and `--dev` flip either. The layer sets
`NEXTAUTH_URL` and `FRONTEND_URL` and nothing else: `NEXT_PUBLIC_API_URL` is
the relative `/backend/api/v1`, and `MEDIA_BASE_URL`,
`STRIPE_STUB_CHECKOUT_BASE_URL`, `STRIPE_SUCCESS_URL` and `STRIPE_CANCEL_URL`
derive from `FRONTEND_URL` in the backend.
`INTERNAL_API_URL` (the frontend container's own calls to
`http://backend:8000`) is not part of it and cannot be pointed elsewhere.

**The cookie caveat.** The session cookie is bound to `NEXTAUTH_URL`, so once
the layer is on, *this machine too* must use the `WEB` address — signing in
at `http://localhost:3000` no longer works. Use a fresh or incognito window
after every switch; a cookie left from the previous address gets in the way.

### Same Wi-Fi (LAN)

```bash
./scripts/remote-up.sh lan
```

Detects the host's IP (`ipconfig getifaddr en0`/`en1` on macOS, `hostname -I`
on Linux; `REMOTE_HOST_IP=<ip>` overrides the detection), writes
`.env.remote` with `WEB=http://<ip>:3000`, starts the stack and prints the URL
to open on the other device. By hand:

```bash
cp .env.remote.example .env.remote   # then set WEB to http://<ip>:3000
docker compose --env-file .env --env-file .env.remote up -d -V
```

If macOS asks whether Docker may accept incoming network connections, allow
it. Note that the dev stack also publishes the API on 8000 and PostgreSQL on
5432 with the dev credentials (TODO.md S25): on a network you do not control,
prefer ngrok, which exposes only the one tunnelled port.

### From anywhere (ngrok)

Needs [ngrok](https://ngrok.com/download) on `PATH`, an account
(`ngrok config add-authtoken <token>`) and one tunnel in the agent's
configuration — `"$HOME/Library/Application Support/ngrok/ngrok.yml"` on
macOS, `~/.config/ngrok/ngrok.yml` on Linux:

```yaml
tunnels:
  web:
    proto: http
    addr: 3000
    domain: <your-domain>.ngrok-free.dev
```

The `domain:` line is a one-off: a free account has one static domain —
reserve it at https://dashboard.ngrok.com/domains and name it here, so the
address the session cookie is bound to is the same on every run. Without it
the hostname changes at every agent start (the script says so and goes on).

```bash
./scripts/remote-up.sh ngrok
```

Starts `ngrok start --all` in the background if the agent is not running,
waits for its local API (`http://127.0.0.1:4040/api/tunnels`), reads the
public URL of the tunnel to port 3000, writes `.env.remote` with it, starts
the stack — the production build, seeded (`--dev` for the dev stack) — and
prints it. Without the tunnel it prints the YAML above and
exits 1; with a second tunnel on the same URL (a leftover `api` tunnel from
the two-URL setup — a free account has one domain, and ngrok pools tunnels
that share it, sending requests to port 3000 or 8000 at random) it names the
tunnel to remove and exits 1. By hand: start the tunnel yourself, put its URL
in `WEB`, and run the layered command.

Free-plan notes:
- **Interstitial page** (`ERR_NGROK_6024`): a browser's first visit to a
  free hostname gets ngrok's "You are about to visit…" page. Click through
  once; the cookie it sets covers the whole origin, and since the API calls
  are same-origin now they pass with it (the two-origin setup of D19 could
  not — its cross-origin API calls carried no cookie).
- **Limits**: the free plan caps the number of simultaneous endpoints and
  agents and the monthly traffic; one tunnel is well within them.
- `https://` means NextAuth sets secure cookies; nothing to configure.

### Going back

```bash
./scripts/remote-up.sh off
```

Recreates the dev stack from plain `.env` (`docker compose up -d -V`; a
production-build share session's containers are replaced in place — same
project, same database and media volumes), reminds you to stop ngrok if it
is still running (`pkill -f 'ngrok start'`) and to open
`http://localhost:3000` in a fresh window. `.env.remote` stays on disk,
ignored until the layered command runs again.

---

## Running locally (without Docker)

### Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env  # the repo root holds the single env template
# Start Postgres separately (e.g. via OrbStack or brew)
alembic upgrade head     # the app does not create tables; migrations do
uvicorn app.main:app --reload
```

### Frontend
```bash
cd frontend
npm install
cp .env.local.example .env.local  # fill in values
npm run dev
```

`npm run dev` and `npm run start` run `frontend/server.js`: Next.js with one
addition — it appends the connecting client to `X-Forwarded-For` before the
`/backend/*` proxy forwards a request, because Next's own proxy does not and
the API's rate limiter keys on it (TODO.md D20). The proxy forwards to the
origin of `INTERNAL_API_URL` (`http://localhost:8000` when unset), so a
natively run backend on 8000 is reached at `http://localhost:3000/backend/…`
with nothing to configure.

`NEXTAUTH_SECRET` must be explicitly configured in `frontend/.env.local` (or the
process environment), including for `npm run build`. Missing or blank values
stop the frontend with a configuration error. The example value is for local
development only; generate a private value for deployments.

---

## Project Structure

```
spacerental/
├── backend/              # FastAPI app
│   └── app/
│       ├── models/       # SQLAlchemy models (multi-tenant with org_id)
│       ├── schemas/      # Pydantic v2 schemas
│       ├── routers/      # API routes
│       ├── auth.py       # JWT issuance + Argon2id password hashing
│       └── seed.py       # Demo data
├── frontend/             # Next.js 14 app
│   ├── app/              # App Router pages
│   │   ├── (auth)/       # Sign-in / sign-up pages
│   │   ├── spaces/       # Public space browsing + booking
│   │   ├── dashboard/    # User bookings & packages
│   │   └── admin/        # Admin panel
│   ├── components/       # UI, layout, landing, booking, admin
│   ├── lib/              # API client, utils
│   └── types/            # TypeScript types
├── docker-compose.yml
└── API_SPEC.md           # Full API contract
```

## Multi-tenancy
Every table has `org_id`. Adding a second space operator = new row in `organizations` + membership. No code changes needed.

## Database migrations

Alembic owns the schema everywhere except the test suite. The application never
creates tables: `backend/docker-entrypoint.sh` runs `alembic upgrade head`
before uvicorn starts, so `docker-compose up` on a fresh clone comes up
migrated. Only `backend/tests/conftest.py` builds tables straight from
`Base.metadata`, because each test wants a throwaway schema in milliseconds.

A retained database from before Alembic ownership can contain tables without a
matching migration history. The entrypoint recognizes duplicate-object errors
and prints diagnostic guidance; that error alone does not prove a missing
`alembic_version` table or that stamping is safe. Back up retained data and inspect
its schema and migration state before reconciliation. Do not stamp a revision
unless every schema change in that revision is already present. Do not delete a
retained volume to silence migration errors.

After changing a model:

```bash
docker-compose exec backend alembic revision --autogenerate -m "what changed"
# review the generated file, then:
docker-compose restart backend        # the entrypoint applies it
```

Check model drift on the development database with:

```bash
docker-compose exec backend alembic check
```

The `Migrations` workflow verifies upgrade → check → downgrade → upgrade → check
against its own empty PostgreSQL database, including no leftover tables/enums.
Never run `alembic downgrade base` against retained development or production
data to perform this check. A failed `alembic check` indicates schema/model drift;
inspect the diff before deciding whether a migration or metadata repair is needed.

## Implemented foundations and remaining work

- Stripe checkout and signed completion handling exist for hourly bookings and
  pack purchases, with a walkable local stub checkout. Abandoned holds, payment
  recovery and refunds remain C03/O02.
- Pack redemption confirms immediately and restores hours on eligible
  cancellation. Customer signup joins the configured location as a member (C01).
  The complete isolated package redemption/cancellation journey remains C02.
- **One avulso price per organisation** (U05): the price of an hour booked
  without a pack is `organizations.payg_hourly_rate`, edited in Admin →
  Pacotes ("Preço avulso") next to the pack prices, and the same in every
  room. Every charge and every room payload reads it through
  `Room.effective_hourly_rate`; a booking keeps the price it was made at
  (`bookings.hourly_rate`), so a change never reprices what exists. An
  organisation that never set one (its rooms had different prices when
  migration 0024 ran) keeps charging each room's own rate until it does.
- **Booking is hourly only**: one or more contiguous hours, picked on a day
  ("Dia") or week ("Semana") calendar view. The week is the default from 1024px
  up, the day below; the customer's own choice sticks for the browser session.
  There are no half-day, full-day, monthly or recurring products. Anything else
  goes through the contact note on the booking page and in the confirm dialog,
  which mails the public contact address (`frontend/lib/contact.ts`).
- **One space, no "choose a space" step**: while exactly one active space is
  public, the landing page lists its rooms, `/spaces` is that space's rooms
  view, and navigation says "Salas". A room card deep-links to
  `/spaces/<id>?room=<roomId>`, which opens that room's calendar. Add a second
  space and the spaces list comes back with no code change
  (`frontend/lib/hooks/useSingleSpace.ts` is the one place that decides).
- **A space has a real location**: address, postcode and optional coordinates,
  edited in the admin space form. Customers get the hours, the contact email,
  the address with a "Como chegar" link, and an OpenStreetMap map that is on
  the page from the start (L04).
- Weekly series are an explicit opt-in pending UTC foundation, parked by the
  owner on 2026-09-19 (flag off, code left in place; R02/R03/R99 DEFERRED).
- Opening hours are the space's wall clock (R01, opening-hours slice):
  `spaces.timezone` (Europe/Lisbon for the pilot) is the clock every room's
  availability rules are read on, so "08:00–22:00" is 08:00–22:00 on the door
  in summer and winter; bookings and slots stay UTC instants. The recurrence
  slice of R01 stays with the parked series work.
- Email confirmation/cancellation uses stub/live gateways and in-process
  background tasks. Durable jobs/retries remain O01.
- Smart-lock stub lifecycle is Q28; live startup is gated until durable
  identifiers and retry state exist (O04).
- Admin booking pagination and PT/EN marketing/layout translation are present.
  Booking and admin copy remain Portuguese. Further pagination/i18n are deferred.

**Rate limiting has two stores** (`RATE_LIMIT_STORE`, `backend/app/ratelimit.py`).
`memory`, the default, keeps sliding windows in this process: exact for one
process, multiplied by the number of uvicorn workers otherwise. `postgres`
(what production runs, N02) keeps fixed-window counters in the
`rate_limit_hits` table, shared by every worker and replica, so a limit means
what the `.env` says. The hold sweeper (`backend/app/holds.py`) runs once per
deployment under a PostgreSQL advisory lock (N01); the deploy itself and the
backup timer are the parts still bound to one host.

## Room and space photos

Operators upload photos from the admin (rooms and spaces); customers see them in
a carousel on the room cards and, for the room being booked, as a mosaic
(≥1024px: the first photo big on the left, the rest in a grid; below that a
full-width carousel) with a full-screen gallery behind "Mostrar todas as
fotos". Storage sits behind a gateway (`backend/app/media.py`) like payments,
email and locks. `MEDIA_STORAGE=local` is the default: processed photos (WebP,
metadata stripped, 1600px + a 480px thumbnail) live in the `media` Docker volume
and the API serves them read-only at `/media`. No account or credentials.
`MEDIA_STORAGE=s3` (E18, what production runs) puts the same keys in
`MEDIA_S3_BUCKET` under `MEDIA_S3_PREFIX` with the credentials of the
environment (the instance role) and serves them through a CloudFront
distribution — `docs/runbooks/aws.md`, Phase 4.5; `tests/test_media_s3.py`
exercises it against an in-process S3 (moto), no account needed. Any other
value stops the backend at startup rather than quietly writing to local disk.

- `MEDIA_BASE_URL` (unset = `<FRONTEND_URL>/backend/media`, the API's `/media`
  through the frontend's proxy, D20) is the browser-facing URL of that
  directory; under `s3` it is mandatory — the CloudFront origin — and the API
  mounts no `/media`.
- Without Docker, files go to `backend/media/` (gitignored).
- `python -m app.seed` gives each demo room the four illustrated room scenes
  from `flowspace-site/assets/img/room-photos/` (`sala-01..04.webp` and their
  thumbnails — the same four for every room, until real photos replace them),
  copied through the same storage as uploads. Compose mounts that folder into
  the backend container and sets `SEED_PHOTOS_DIR=/app/seed-photos`; a native
  run finds the repo's copy by itself, and any other location can be given
  with `SEED_PHOTOS_DIR`. Re-seeding replaces the seed's own photos (and the
  gradients an older seed generated) and leaves an operator's uploads alone.
- Removing the volume (`docker compose down -v`) removes the photos with the
  database, which keeps the two consistent — it is for a disposable stack, not
  a migration.
- The backend image runs as a non-root user (Q53). A `media` volume created by
  an earlier, root-running image makes uploads fail with `EACCES`; fix it once,
  in place, without touching the database:
  `docker compose run --rm --user root backend chown -R app:app /var/lib/spacerental/media`

## Third-party integrations (stub/live)

Stripe, email (SES/Resend), and smart locks (Nuki, L01) sit behind credential-free stub
interfaces. `STRIPE_MODE`, `EMAIL_MODE` and `SEAM_MODE` default to `stub`; all tests
run without third-party accounts or network access.

**Email** (`backend/app/email.py`): with `EMAIL_MODE=stub` (the default)
every message is logged and kept in process memory, and — with the explicit
opt-in `TEST_HOOKS_ENABLED=true` (the dev Compose stack sets it; the app's
default is off) outside `APP_ENV=production` — listed by `GET
/__test__/emails` (the last 20: to, subject, reply_to, links). That hook is how the
password-reset browser test follows the link nobody can otherwise receive
locally; the route does not exist without the opt-in or on a production
app, and `tests/test_password_reset.py` proves both. The reset
flow itself: `POST /auth/password-reset/request` always answers 202 with the
same sentence (nobody learns whether an email has an account); the link in
the email is single-use and lives 60 minutes; `POST /auth/password-reset/
confirm` sets the password and signs every earlier session out (`users.
token_version`, carried in the JWT as `tv`; in the signed-in areas the app
also ends the NextAuth session on the first 401 and the dashboard layout
checks the token server-side, so a stale browser lands on
`/sign-in?session=expired`; public pages keep B14's "Entrar e continuar a
compra"). An
operator can send the same
link from the customer's page or set a password directly (`/admin/users/
{id}/password-reset`, `/set-password`); a suspended account
(`users.disabled_at`) can do none of it.

### Pôr os emails a funcionar (SES ou Resend)

Em modo de teste (`EMAIL_MODE=stub`, o valor por omissão em todo o lado) **nenhum
email sai da máquina**: a mensagem de reposição de password, as confirmações
de reserva e os pedidos de ajuda ficam registados no processo da API. É
este o motivo mais frequente para "o email nunca chega". O painel de
administração mostra o modo em **Definições → Email** (B61), com um botão
"Enviar email de teste" que envia uma mensagem curta para o endereço do
próprio administrador, de forma síncrona, e devolve o erro do fornecedor
quando o envio falha; a mesma secção lista as últimas falhas de entrega.

Para ler os emails em modo de teste:

```bash
docker compose logs backend | grep "STUB EMAIL"      # cada mensagem, com o texto
curl -s http://localhost:8000/__test__/emails | jq    # as últimas 20, com as ligações
```

(A segunda rota existe apenas com `TEST_HOOKS_ENABLED=true` — ligado no
Compose de desenvolvimento — fora de `APP_ENV=production`.)

Para ver os modelos sem enviar nada (U09), com dados de exemplo — um `.html`
e um `.txt` por mensagem, a confirmação, a alteração e o cancelamento de
reserva em português e em inglês:

```bash
docker compose exec backend python -m app.email_preview /tmp/emails
docker compose cp backend:/tmp/emails ./emails   # depois abra ./emails/booking-confirmed.pt.html no browser
```

Todos os emails HTML usam a mesma moldura (`_branded()` em
`backend/app/email.py`): uma tabela de 600 px com estilos em linha, o
logótipo pequeno na assinatura e uma paleta escura para os clientes que a
pedem. **Língua:** a confirmação e o cancelamento de reserva existem em
português e em inglês. O servidor não guarda a língua do cliente: a app envia
a língua da interface em `Accept-Language` em cada pedido, o pedido do
próprio cliente decide a língua do email que provoca, a sessão de Checkout
leva-a nos metadados até ao webhook que confirma a reserva paga, e uma ação
do operador (confirmar, mover, cancelar) envia em português. Os restantes
emails são só em português.

**Em produção o envio é feito pelo Amazon SES** (`EMAIL_MODE=ses`, E20), com
as credenciais do próprio servidor (a instance role) e sem nenhuma chave no
`.env`: o Terraform verifica o domínio (`infra/prod/email.tf`), o operador
acrescenta os registos DNS que ele imprime e pede uma vez a saída da
"sandbox" do SES — passo a passo em `docs/runbooks/aws.md`, Fase 4.1. A
API arranca com `Email mode=ses from=…` e recusa-se a arrancar sem
`AWS_REGION`. Uma recusa do SES (domínio por verificar, conta ainda em
sandbox) aparece em **Definições → Email** e em "Últimas falhas".

Para enviar emails pelo Resend (o segundo fornecedor, `EMAIL_MODE=live`):

1. Crie uma conta em https://resend.com e, em **Domains → Add domain**,
   adicione `flowspace.pt`.
2. Acrescente no DNS do domínio os registos que o Resend apresenta — o SPF
   (TXT), o DKIM (TXT ou CNAME, com o nome que ele indica) e o DMARC (TXT em
   `_dmarc`) — e espere até o domínio aparecer como **Verified** (minutos a
   algumas horas, consoante o DNS).
3. Em **API Keys**, crie uma chave com permissão de envio e guarde-a: só é
   mostrada uma vez.
4. No `.env`:
   ```
   EMAIL_MODE=live
   RESEND_API_KEY=re_...
   EMAIL_FROM_ADDRESS=FlowSpace <no-reply@flowspace.pt>
   ```
   (`EMAIL_FROM_ADDRESS` tem de ser do domínio verificado; `SUPPORT_INBOX_EMAIL`
   é para onde vão os pedidos de ajuda.)
5. Reinicie a API — `docker compose up -d backend` — e confirme no arranque a
   linha `Email mode=live from='FlowSpace <no-reply@flowspace.pt>'` em
   `docker compose logs backend`. Em modo `live` sem `RESEND_API_KEY` a API
   recusa-se a arrancar em vez de voltar silenciosamente ao modo de teste.
6. Em **Definições → Email**, carregue em "Enviar email de teste" e confirme a
   receção na sua caixa de correio. Uma recusa do Resend (domínio por
   verificar, chave inválida) aparece ali mesmo e em "Últimas falhas".

Sem fila nem repetição: um envio que falha é registado (log e "Últimas
falhas") e não é tentado de novo — O01 no `TODO.md`.

**Smart locks** (`backend/app/locks.py`, `backend/app/access.py`, L01): one
PIN per customer, issued on their first confirmed booking (every checkout
path) and shown on the dashboard — not a code per booking. The PIN is
encrypted at rest and reconciled onto the lock by the sweeper pass
(`backend/app/holds.py`), so a lock outage never fails a payment; an idle
customer loses the slot after `ACCESS_DORMANCY_DAYS` and gets it back on their
next booking. `LOCK_PROVIDER=stub` is an in-memory, credential-free lock for
local use and tests; `LOCK_PROVIDER=nuki` talks to the Nuki Web API (token +
`ACCESS_PIN_KEY` required, validated at boot). The local stack maps every
space to one lock (`NUKI_DEVICE_ID_MAP={"*":…}`), so a confirmed booking shows
the dashboard access card. The operator sees status and can rotate/revoke/open
the door, never the clear PIN. See `docs/runbooks/nuki.md`.

To exercise the complete lifecycle locally:

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec -T backend python -m app.seed
# Sign in at http://localhost:3000, book a future slot and pay on stub checkout.
# GET /api/v1/bookings/me with that user's Bearer token exposes access_code.
# Cancel the booking; the subsequent response has no access_code.
docker compose -f docker-compose.test.yml up --build --abort-on-container-exit
```

Unpaid hourly bookings hold their slot for `BOOKING_HOLD_MINUTES` (default
15) while the customer is on Checkout (C03). After that the row reads as
`expired`, the hour is bookable again, and the customer can retry from the
dashboard ("Pagar agora" / "Tentar pagar de novo") if it is still free.
Pressing **Cancelar** on the stub checkout page expires the hold at once.
Expiry is evaluated when availability, conflicts or the customer's bookings
are read; there is no background sweeper yet. A payment that arrives after
the slot was taken by someone else is kept as `paid_unfulfilled` (visible to
the customer and in the admin table) until refunds exist (O02).

```bash
# Walk it locally: book, leave the stub page without paying, then
# open http://localhost:3000/dashboard -> "Pagar agora" -> "Pagar".
# Or press "Cancelar" on the stub page and watch the hour turn green again.
# Shorten the hold to see expiry quickly:
BOOKING_HOLD_MINUTES=1 docker compose up -d backend
```

"Onde estamos" (landing page in single-space mode, and the top of the rooms
page) shows the address, "Como chegar", the contact email, the opening hours
derived from the rooms' availability rules (union across rooms, read as the
space's wall clock, R01) and a click-to-load OpenStreetMap frame
centred on the pin. `CONTACT_PHONE` in `.env` (Compose hands it to the
frontend as `NEXT_PUBLIC_CONTACT_PHONE`) adds a phone line when set; it is
empty by default and no line is rendered.

A customer may book at most `BOOKING_MAX_ADVANCE_DAYS` days ahead (default
30, H01): a later `start_time` is refused, `GET /rooms/{id}/availability`
reports those hours with `reason: "beyond_window"` (and `"past"`, `"booked"`,
`"blocked"` for the others) and refuses a `date` past the window, and the
calendar disables › once the next day/week lies past it, with the hint
"Reservas abertas até <data>". Operators have no horizon: the admin calendar
and `POST /admin/bookings` / `PUT /admin/bookings/{id}` work at any date.
The operator's move and block forms show and take the room's space clock
(`Space.timezone`, R01; `frontend/lib/spaceClock.ts`), not the browser's,
and a new space starts on the organisation's timezone from `/admin/settings`
with its own override.
Compose hands the same value to the frontend as
`NEXT_PUBLIC_BOOKING_MAX_ADVANCE_DAYS`; outside Compose set both.

```bash
# Try a short horizon: › stops after a week and day 8 answers 400.
BOOKING_MAX_ADVANCE_DAYS=7 docker compose up -d --build backend frontend
```

Cancelling a paid booking never refunds money (K01): the paid hours —
`total_amount / hourly_rate`, at the price the booking was made at (U05) — go
to the customer's hour bank as a
"Crédito — cancelamento de <data>" row that spends like any pack, valid for
`CANCELLATION_CREDIT_VALIDITY_DAYS` (default 365; Compose hands it to the
frontend as `NEXT_PUBLIC_CANCELLATION_CREDIT_VALIDITY_DAYS` for the cancel
dialog's wording). The customer's cancel dialog and the cancellation email
say so; the operator's cancel dialog has "Creditar as horas ao cliente"
ticked by default and needs a reason when unticked. Reinstating a cancelled
booking takes the credit back unless some of it was already spent (409).

```bash
# As a customer (stub gateways): book 2h hourly, pay on the stub page, then
# cancel from /dashboard — "Os seus packs" lists the 2h credit; book 2h
# again with "Usar horas do pack": confirmed, no checkout.
cd frontend && npx playwright test tests/e2e/cancellation-credit.spec.ts
```

When the hour bank cannot cover a booking (K02), the booking modal offers
"Comprar um pack" next to paying by the hour — first for a customer who
never bought one — with the packs on sale inline. "Comprar" starts the
purchase with `return_to` = the booking page and its slot
(`/spaces/<id>?room=&start=&end=`), so Checkout (Stripe or the stub) lands
back on that slot: the page shows the outcome, reopens the modal with the
new pack preselected if the hours are still free, or the "já está
reservada" notice if someone took them meanwhile. The slot is not held
during the detour.

```bash
# As a fresh customer: pick 2h → "Comprar um pack" → "Comprar" → "Pagar" on
# the stub page → back on the same slot, "Usar horas do pack" preselected.
cd frontend && npx playwright test tests/e2e/pack-upsell.spec.ts
```

---

## Production (AWS)

The repository deploys itself to one arm64 EC2 instance behind Caddy with
RDS, backups and CloudWatch, from GitHub, once the owner arms it — nothing
runs in AWS until the repository variables `INFRA_ENABLED` and
`DEPLOY_ENABLED` are set. The owner's manual, phase by phase, is
[docs/runbooks/aws.md](docs/runbooks/aws.md). The pieces:

- `docker-compose.prod.yml` + `docker-compose.prod.awslogs.yml`, `deploy/`
  (Caddyfile, `maintenance/index.html` — what Caddy answers with, 503 and
  `Retry-After`, while a deploy replaces the app or the app is down (U02) —
  `deploy.sh`, `db-bootstrap.sh`, `backup.sh`, `restore.sh`,
  the backup timer and its failure unit, `cloud-init.yaml`) and
  `.env.production.example`, every variable documented. With
  `APP_ENV=production` the backend refuses to start on a development
  default (`backend/app/config.py`) and the frontend refuses the
  development `NEXTAUTH_SECRET`. The app connects to RDS as its own role,
  composed into `DATABASE_URL` by `deploy.sh` at deploy time (E09); a deploy
  that does not get healthy rolls itself back (E14); the host keeps two
  releases' images (E13); a missing backup is an alarm (E15).
- `python -m app.bootstrap --name FlowSpace --slug flowspace --admin-email …`
  creates a real organisation once — space, rooms, pack, the first admin
  without a password and the "Defina a sua password" link printed (and
  emailed in live mode); `--room "Nome:preço"` and `--pack
  "Nome:horas:preço:dias"` override the site's defaults. `python -m app.seed`
  (demo data, a published password) refuses to run in production.
- The whole stack runs on a laptop without AWS, exactly as CI runs it:

  ```bash
  KEEP=1 PROD_STACK_HTTPS_PORT=8443 PROD_STACK_HTTP_PORT=8080 scripts/tests/prod-stack.sh
  PROD_STACK_HTTPS_PORT=8443 PROD_STACK_HTTP_PORT=8080 scripts/tests/backup-restore.sh
  scripts/tests/prod-stack.sh down
  ```

  (health through Caddy, bootstrap, sign-up, a booking, the rate limiter's
  proxy identity, a signed Stripe webhook, `deploy.sh` with its rollback,
  the maintenance page during a deploy and with the frontend stopped; then
  dump → drop → restore).

## Testing

The project has three layers of automated tests plus a pre-commit hook system.

### Backend (pytest)
Run the isolated backend test stack via Docker (recommended):
```bash
docker-compose -f docker-compose.test.yml up --abort-on-container-exit --build
```
This spins up a throwaway Postgres and runs the full pytest suite against it,
in parallel: `pytest -n auto` (pytest-xdist) starts one worker per CPU and
`tests/conftest.py` gives each worker its own database
(`spacerental_test_gw0`, `gw1`, …), created before its first test and dropped
after its last, so the workers never truncate each other's tables. The
PostgreSQL user must be allowed to `CREATE DATABASE` (the Compose and CI users
own their cluster). A plain `pytest` run stays serial on the configured
database.

Or run locally (requires Postgres on `localhost:5432` with a `spacerental_test` DB):
```bash
cd backend
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql+asyncpg://spacerental:spacerental@localhost:5432/spacerental_test pytest -n auto
```

Backend tests run on every PR that touches `backend/**` via `checks.yml` →
`.github/workflows/backend-tests.yml` (see "CI" below).

### Frontend unit tests (Vitest + Testing Library)
```bash
cd frontend
npm install
npm test           # one-shot
npm run test:watch # watch mode
```
Covers `lib/api.ts` response-shape extraction, utility helpers, and key components (Hero, Pricing, SignInForm).

### End-to-end tests (Playwright)

> After changing `frontend/package-lock.json`, recreate the frontend container
> with `docker compose up -d --build -V frontend`: its `node_modules` live in
> an anonymous volume that a plain `--build` keeps, so the browser would still
> be testing the old dependencies.
The suite runs against the **e2e stack** — the dev Compose file plus the
`docker-compose.e2e.yml` overlay — not the dev server:
```bash
docker compose -f docker-compose.yml -f docker-compose.e2e.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.e2e.yml exec -T backend python -m app.seed
cd frontend
npx playwright install --with-deps chromium
RECURRING_BOOKINGS_ENABLED=true npm run test:e2e
```
The overlay is **for the test stack only**: the frontend is the production
build (`frontend/Dockerfile` target `runner`, `npm run start`, so pages are
not compiled on first visit mid-test), the backend runs without `--reload`, the
weekly-series flag is on (as in CI; the Playwright process needs
`RECURRING_BOOKINGS_ENABLED=true` too, which is why it is on the command), and
the rate limits are raised to values a parallel suite cannot reach. The
product defaults (10 auth requests and 120 public reads a minute, 5 help
requests an hour) are unchanged in `app/config.py`, `docker-compose.yml` and
`.env.example`, and `backend/tests/test_ratelimit.py` still proves them;
against the plain dev stack the parallel suite would be throttled on the
second worker.

Every test owns its data (`tests/e2e/fixtures.ts`): a room of its own in the
seeded space (the seeded rooms are read-only for the suite), a fresh customer,
and a day shifted per worker, so files and tests run `fullyParallel` and the
whole suite takes about a minute locally. Set `E2E_BASE_URL` if your stack
runs on a non-default URL, and `E2E_API_URL` (default
`http://localhost:8000/api/v1`) when the backend does too — the specs call
the API directly for setup and read the stub mailbox at
`<API root>/__test__/emails`. The suite still assumes **exactly one public
space** (single-space mode; `single-space.spec.ts` and one `photos.spec.ts`
test skip themselves otherwise, TODO.md Q43). Each help request sends two
emails (K03): one to `SUPPORT_INBOX_EMAIL` (default
`geral+support@flowspace.pt`, Reply-To the requester, with a link to the
request in the admin inbox) and a copy to the requester (Reply-To the inbox);
`help.spec.ts` reads both from the stub mailbox.
On a laptop, keep it awake for the run (`caffeinate -i npm run test:e2e` on
macOS): a machine that sleeps mid-run produces timeouts that look like failures.

### Brand mark and wordmark in the app (B51)

`public/brand/` is the static site's brand set, byte for byte
(`tests/lib/brandParity.test.ts`). `scripts/brand-paths.mjs` turns
`logo-mark.svg` and `wordmark.svg` into two generated modules (`npm run
brand:paths`; `Brand.test.tsx` fails when they are stale):
`brandPaths.generated.ts` — the path data, imported only by `<BrandSymbols>`,
a server component in the root layout that inlines them once as `<symbol>`s
— and `brandBoxes.generated.ts` — viewBox and size, for `<BrandMark width>` /
`<BrandWordmark height>`, client components that draw them with `<use>`.
Inline SVG, no request, `currentColor`, and no path data in the browser
bundle: a test pins that the drawers import the boxes, never the paths or
`BrandSymbols` (the landing's JS budget caught the first version at +13 KB). The hero
(`components/landing/Hero.tsx`) shows the mark as the illustration from
1024px and as a watermark under it (`--hero-watermark-opacity` in
`globals.css`); the Navbar shows the wordmark alone at 22px; the Footer keeps
the white lockup (`BrandLogo`). The static site renders the same markup from
its generator — `tests/e2e/hero-logo.spec.ts` and the site's smoke suite
assert the same numbers.

## Indexing policy (S2.1)

The app is not meant to be found — flowspace.pt (`flowspace-site/`) is. Every
route renders `<meta name="robots" content="noindex, follow">` (root
metadata, `lib/seo.ts`); the landing adds `<link rel="canonical"
href="https://flowspace.pt/">`; the private surface (`/dashboard`, `/admin`,
`/sign-in`, `/reset-password/**`) says `noindex, nofollow` and also answers
with an `X-Robots-Tag` header (`lib/robotsHeaders.js`, applied by
`next.config.js`), which covers the redirects those routes give a crawler.
`/robots.txt` allows crawling (a `Disallow: /` would hide the noindex and
kill link previews) and names no sitemap. The Open Graph card stays, so a
shared app link still unfurls. `tests/e2e/seo-policy.spec.ts` pins all of it.

## Performance harness

Three measurements, all local, none needing credentials (TODO.md P1.1). Every
performance claim in the P-series is a before/after taken with these.
```bash
# Browser: per page TTFB, FCP, LCP, requests by type, bytes on the wire and the
# API waterfall, median of 3 cold loads (PERF_RUNS). Needs the e2e stack above
# (production build); writes frontend/perf-results/<page>.json and summary.md.
cd frontend && npm run perf:web
# Bundles: gzipped first-load JavaScript per route from the manifests of a build.
npm run build && npm run perf:sizes          # frontend/perf-results/sizes.json
npm run analyze                              # @next/bundle-analyzer treemaps in .next/analyze/
# API: the three key reads on a 10 000-booking organisation — bytes per row,
# statements per request (and how many write), the planner's choice, in-process
# latency. Deselected from the default run; writes backend/perf-results/api.json.
docker compose -f docker-compose.test.yml run --rm backend-tests pytest -m perf
```
The Playwright project is `perf` (`playwright.perf.config.ts`), separate from
the e2e suite so neither runs the other; it honours `E2E_BASE_URL` and
`E2E_API_URL` like the e2e specs.

**Budgets** (P2.4) are the numbers measured, with a little headroom, never
aspirations: `frontend/perf-budget.json` (per page: LCP, JavaScript before
`load`, requests, API calls — asserted by `perf:web`) and `BUDGET` in
`backend/tests/perf/test_read_paths.py` (bytes per row, statements and
writes per request). When a change moves a number for a good reason, change
the budget in the same PR and say why. CI runs both as the `perf-web` and
`perf-api` jobs (`.github/workflows/perf.yml`, called by `checks.yml`);
they are informational — not part of `required-checks` — until they have
been stable for a while, and each uploads its measurements as an artifact
(`perf-web`, `perf-api`). The before/after of every performance task is in
TODO.md's P-series.

**What the API does for caches** (P2.1): responses above 1 KiB are gzipped
for a client that accepts it; every response carries a `Cache-Control` by
class — photos immutable for a year, the anonymous catalog shareable for a
minute, availability `no-cache`, everything authenticated `no-store` —
see the table in API_SPEC.md.

**Hold sweeper** (P2.2): a task started with the API flips lapsed unpaid
holds to `expired` every `HOLD_SWEEP_INTERVAL_SECONDS` (default 60, 0 off),
so the dashboard and balance reads write nothing. Single-replica by design,
like the rate limiter.

**Production server** (P2.3): the backend image's command is
`uvicorn --workers ${WEB_CONCURRENCY:-1} --proxy-headers --timeout-keep-alive 15`
with `ORJSONResponse` rendering the JSON and `pool_pre_ping` on the engine.
`WEB_CONCURRENCY` defaults to 1 on purpose: the rate limiter and the hold
sweeper live in each process, so more workers multiply the limits — see
`.env.example` for the pool arithmetic before raising it.

### Pre-commit hooks
The repo ships with a `.pre-commit-config.yaml` that runs trailing-whitespace fixes, YAML linting, ruff on `backend/`, and frontend `tsc --noEmit` on every commit. Backend pytest and frontend Vitest run on push.

```bash
pip install pre-commit
pre-commit install              # installs the pre-commit hook
pre-commit install -t pre-push  # installs the pre-push hook
```

### CI

One workflow, `checks.yml`, runs on every pull request and on pushes to
`main`. Its `changes` job classifies the diff and calls the real workflows as
reusable workflows only where their area changed: `lint.yml` (Ruff check +
format, ESLint, `tsc`, the Compose render check, and shellcheck /
actionlint / the cloud-init schema / `deploy.sh`'s dry run for the
production files), `backend-tests.yml` (`pytest -n auto`),
`migrations.yml` (upgrade → check → downgrade → upgrade on an empty
PostgreSQL), `frontend-tests.yml` (Vitest + `next build`), `e2e.yml` (two
shards of the Playwright suite, 4 workers each, against the e2e stack built
with `docker buildx bake` and the Actions layer cache; `merge-reports` joins
the shards into one HTML report, uploaded on every run, with stack logs and
traces on a failure), `prod-stack.yml` (the production Compose stack behind
Caddy, end to end, then a backup → restore round trip — see "Production
(AWS)") and `docs-sync.yml` (AGENTS.md = CLAUDE.md). It ends in
**`required-checks`**, which passes when every area either succeeded or was
skipped because its paths did not change — so a docs-only PR is never blocked
by a status that will not be reported.

**Branch protection:** require the single status check `required-checks`
(Settings → Branches → the `main` rule → "Require status checks to pass" →
add `required-checks`). Nothing else needs to be required; the per-area
checks are its inputs. `security.yml` (CodeQL on `main` and weekly;
`pip-audit` and `npm audit --audit-level=high` on PRs, reporting until
2026-10-19) and the Pages deploy run on their own and are not required.
Every `uses:` is pinned to a commit SHA, with the version in a trailing
comment; `.github/dependabot.yml` keeps the pins and both dependency trees
current weekly. `.github/CODEOWNERS` asks the owner to review workflow,
auth, payment and migration changes.

### Experimental weekly series

Weekly recurrence is a foundation for local testing, disabled by default. Set
`RECURRING_BOOKINGS_ENABLED=true` in `.env` and recreate both services with
`docker compose up -d --build backend frontend` to opt in. The API creates pending occurrences
without checkout; an administrator must handle them manually. Keep this disabled
for customer use until series payment and local-time scheduling are complete.
Times recur in UTC and therefore shift in Lisbon at daylight-saving changes.

Edit/cancel operations lock the rule and affected bookings, preserve history and
apply the same 24-hour cancellation window and notification/credit behavior as
individual bookings. A rejected edit changes no bookings and sends no emails.
The test suite explicitly enables the foundation and also verifies the disabled
API, concurrent edits, cancellation policy and all-or-nothing conflicts.

### Experimental weekly-series UI

Recurring booking controls are hidden by default. Set `RECURRING_BOOKINGS_ENABLED=true`
in `.env` and recreate both services; Compose forwards the same switch to the API
and `NEXT_PUBLIC_RECURRING_BOOKINGS_ENABLED` in Next.js. Outside Compose, set both
explicitly and rebuild the frontend when changing a public environment variable.
The preview uses a fixed UTC cadence (local hours can shift at daylight-saving
changes). Creating a series leaves every occurrence **pending**, with no checkout
or pack debit. The modal requires acknowledgement of manual confirmation/payment.
Paid series, local-time scheduling and full management remain roadmap R01–R03 work.

```bash
RECURRING_BOOKINGS_ENABLED=true docker compose up -d --build
# After seeding as above, sign in and select a room and future slot.
# Toggle “Repetir semanalmente”, choose an end date, then confirm the series.
cd frontend
RECURRING_BOOKINGS_ENABLED=true npm run test:e2e
```


### Customer enrollment and operator setup (C01)

`/sign-up` creates a customer in exactly `CUSTOMER_ENROLLMENT_ORG_SLUG` with the
`member` role. In the local template this is `demo-space`; run the normal seeder
before signup. Set the actual operator slug explicitly elsewhere. An empty or
unknown slug returns 503 without creating an account; setting
`CUSTOMER_ENROLLMENT_ENABLED=false` returns 403 and closes both new signup and
existing-account enrollment. Existing sign-ins and memberships continue working.
Customer signup never creates an organization or grants admin access.

```bash
# From a fresh checkout (preserve existing config on reruns):
if [ ! -e .env ]; then cp .env.example .env; fi
docker compose up -d --build
docker compose exec -T backend python -m app.seed
# Open http://localhost:3000/sign-up and create a unique customer.
# Browse rooms, drag across two free future hours, confirm, then click Pagar
# on the local checkout page. The dashboard shows the confirmed reservation.
cd frontend
npm ci
npx playwright install chromium
npm run test:e2e -- tests/e2e/auth.spec.ts tests/e2e/packages.spec.ts
```

Operator creation is deliberate: `POST /api/v1/auth/register/operator` takes
`{email, password, name}` and creates a new organization owned by that user.
It does not enroll them in any existing location. It uses the same password
validation and shared auth rate limit as customer signup and login. Example
for local stub development only (choose a unique local email on reruns):

```bash
curl --fail-with-body http://localhost:8000/api/v1/auth/register/operator \
  -H 'Content-Type: application/json' \
  -d '{"email":"operator@example.com","password":"local-password123","name":"Local Operator"}'
```

Accounts created by the old signup flow keep their empty organizations and
owner roles. There is no automatic migration or enrollment on login. To join
the configured location explicitly, authenticate and call `POST /auth/enroll`.
The following local script prompts for the existing account and prints only the
resulting membership (requires the backend dependencies):

```bash
docker compose exec backend python -c '
import getpass, httpx
with httpx.Client(base_url="http://127.0.0.1:8000/api/v1") as client:
    login = client.post("/auth/login", json={"email": input("Email: "), "password": getpass.getpass()})
    login.raise_for_status()
    joined = client.post("/auth/enroll", headers={"Authorization": "Bearer " + login.json()["access_token"]})
    joined.raise_for_status()
    print(joined.json())
'
```

Reload the dashboard afterwards, then choose the enrolled location in the
"Organização ativa" selector. Existing accounts may still default to their
original owner organization; membership checks read the database. Repeating
this operation is safe, including concurrent requests: existing member/admin/
owner roles and memberships in other organizations are preserved. No SQL or
schema migration is needed. This explicit API recovery path is intended for
legacy accounts; ordinary new customers use signup.

## flowspace-site

This repo also contains an unrelated static marketing site for the real
flowspace.pt business in `flowspace-site/`, fully decoupled from the
FlowSpace app in `frontend/`/`backend/` (no shared build, no shared server;
they share the brand since W02). See `flowspace-site/README.md`.

**Brand set (B50).** `flowspace-site/assets/img/brand/` is the one source
of the logo, favicons, Open Graph card and email logo (its `README.md` lists
each file). The app serves a byte-for-byte copy from `frontend/public/brand/`
— `tests/lib/brandParity.test.ts` fails if the two drift, so change the
static site's folder and copy it over. Both sites render the horizontal
lockup through `<svg><use href="…/logo-horizontal.svg#lockup">` so the
file's `currentColor` follows the CSS `color` of its link (green in the
header, white in the footer) with one asset; HTML emails close with
`<FRONTEND_URL>/brand/logo-email.png`, 120 px wide, in the signature (U09).
`metadataBase` comes from
`NEXTAUTH_URL`, so Open Graph image URLs are absolute on a deployed app
(Next 14 always uses `localhost` in `next dev`).

### Postgres major upgrade (16 → 18, 2026-10-06)

The Compose files, the CI service containers and the docs track **one**
Postgres major, 18 as of this note; whatever production uses later must match
it. A local `pgdata` volume written by 16 **will not start on 18** — the
container exits with a data-directory version error — and the 18 image
keeps its data in a version-specific subdirectory, so the named volume is
now mounted at `/var/lib/postgresql` (not `…/data`). Local data is
disposable, so reset and reseed:

```bash
docker compose down -v                                   # drops pgdata and media
docker compose up -d --build
docker compose exec -T backend python -m app.seed
# the test stack's database is an anonymous volume; recreate it the same way:
docker compose -f docker-compose.test.yml down -v
```
