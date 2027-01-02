# Outbound IVR & Voice Automation Platform

High-volume outbound voice campaigns through a CPaaS carrier (Twilio
Programmable Voice / Telnyx TeXML): plays audio, collects DTMF through a
configurable IVR tree, optionally bridges to a live agent over SIP, and
streams per-call disposition telemetry to an operator dashboard in real time.

The design goal is not raw throughput. Any competent engineer can push 500
calls per second at a carrier; the carrier then rate-limits you, the analytics
engines tag your numbers "Spam Likely", and your answer rate collapses within
48 hours. The goal is **sustained, deliverable throughput under a hard
compliance envelope**, and every architectural decision is subordinate to that.

> **Compliance.** This platform places automated outbound calls, which is
> heavily regulated — specifically so in the United States. The controls in
> `IVR/COMPLIANCE.md` are enforced in code and are necessary but not
> sufficient. They do not substitute for legal review of your consent model,
> your scripts, or your retention policy.

---

## Layout

| Path | What it is |
|---|---|
| [`IVR/`](./IVR) | Django 5.2 backend — DRF, Celery, Channels, PostgreSQL 16, Redis 7 |
| [`client/`](./client) | React + TypeScript operator portal, and the BFF that fronts it |
| [`docs/`](./docs) | Cross-cutting docs: API gaps, frontend architecture |
| [`PROJECT_STATUS.md`](./PROJECT_STATUS.md) | Current state, open issues and next steps. Read it first |

### Backend

Eight apps, each mapping to a section of the specification:

`accounts` (tenancy, RBAC, API keys, audit) · `contacts` (ingest, E.164
normalisation, dedupe) · `compliance` (DNC, consent, calling windows) ·
`ivr` (flow DSL, validator, runtime, TwiML rendering) · `campaigns` (lifecycle,
pacer, work queue) · `dialer` (token bucket, channel semaphore, multi-carrier failover,
circuit breaker, provider adapters) · `telephony` (webhooks, signature validation,
carrier health API, AMD, call records) · `telemetry` (KPI counters, WebSocket fan-out).

See [`IVR/README.md`](./IVR/README.md) for the reading order,
[`IVR/DECISIONS.md`](./IVR/DECISIONS.md) for why things are the way they are,
and [`IVR/deploy/OPERATIONS.md`](./IVR/deploy/OPERATIONS.md) for running it.

### Frontend

A Vite SPA plus a thin Hono BFF. The BFF holds the credential server-side and
gives the browser a session cookie, so no credential ever reaches the client
and CORS never enters the picture.

**Design.** Light and flat: a pale blue canvas, white rounded cards with thin
borders and one blue for actions and the current screen, with no gradients.
Green, amber and red say how a call or job went. Set in Roboto. Colours, radius,
surfaces, menu rows and table style are defined once in `client/src/index.css`;
shared components are in `client/src/components/ui/`, the page frame (sidebar,
phone drawer and bottom bar) in `client/src/components/shell/`, and icons in
`client/src/components/icons.tsx`. On a phone, table rows show as cards.

**Installable apps.** The portal installs on a phone or computer as two apps:
"Outbound" (the operator portal) and "Admin" (`/admin`). Use **Install app** on a
sign-in screen or in the menu; on iPhone, Safari's Share then "Add to Home
Screen". Manifests, icons and the offline page are in `client/public/assets/pwa/`;
the service worker is served by `client/server/pwa.ts` at `/bff/sw.js`. It only
shows an offline page: no screens or call data are stored on the device, so an
internet connection is needed. Installing needs HTTPS (or localhost). A browser
may stop offering the Admin install once the Outbound app is installed on the same
device, so install Admin first where both are wanted. Sign-ins last 12 idle hours.

**Screens.** The sidebar has three groups: Operations (Campaigns, Flows,
Contact Lists), Analytics (Dashboard, Calls, Jobs, CDR) and Infrastructure (My
Numbers, Audio Library, CLI Pools, Wallets, Tariffs), with account capacity and
Settings below. Compliance, People and Access keys are not on the staff sidebar.

**Long lists.** The server returns 25 records at a time, newest first unless a
list has its own order. Jobs, Active Jobs and the staff portal's lists and
dropdowns read every page (`requestAll` in `client/src/lib/api.ts`, up to 10,000
records). The Campaigns screen and the admin record lists show 25 per page with
page buttons; admin dropdowns offer up to 2,000 records. A filter such as
`?campaign=<id>` accepts only your own organisation's records.

**Create Job options.** "Tries per number" (1-5) redials busy and unanswered
numbers after the chosen gap. A job that includes a US number says who is
calling and offers "press 9" to stop; set `QUICK_DIAL_US_OPT_OUT=false` to turn
that off. One job holds up to about 14,000 numbers. "Spoken voice" picks a female
(default) or male voice for typed messages. "If a machine answers" hangs up
(default) or leaves the message; this has not been verified on a real call.
"Run duration" stops the job on its own after that many minutes; blank runs
until the list is done. "Autostop after" stops the job if that many calls in a
row fail to reach anyone — a dead caller ID or a down carrier — rather than
dialling the whole list to nothing before someone notices; blank turns it off.
Both are also on the full Campaign form's Pace step. A stopped job or campaign
shows why under its name.

**Connecting to a person.** An administrator registers the numbers under System
administration, Scripts, Transfer numbers. They can then be chosen for a key in
Create Job, or as "Transfer To" on a transfer step in the flow builder. The agent
sees the job's caller ID unless the number sets its own. Calls can only be
connected to registered numbers. Not yet verified on a real call.

**Flow builder.** Publishing a draft with unsaved changes asks to save them
first. On a touch screen, drag empty space to move the graph, pinch to zoom, drag
a step by its header, and drag from a step's connector onto another step to link
them. Checked with simulated touch in a desktop browser, not yet on a device.

**Find timing.** On the Call screen, a call that pressed a key shows how long
after that step's prompt started the key arrived — read this off a one-number
test call to set the right delay on a job's DTMF step. Timed server-side from
when the step was handed to the carrier, not from the audio itself, so it is
close but not frame-exact.

**Calls Trend.** The dashboard charts calls per day for the last 7, 30 or 90 days
on the viewer's clock, from `GET /api/v1/calls/trend/?days=7&tz=...`, counted over
every call. The other dashboard figures still use the latest page of calls.

**Starting a job** from the Jobs screen shows any launch warnings first.

**Call report.** The CDR screen has "Download CSV" for owners, administrators
and compliance officers: up to 50,000 calls, newest first, numbers masked.

**Carrier limits.** When every carrier line is busy, the number goes back in the
queue and is retried after a few seconds. A campaign the carrier slows down
resumes by itself after a few minutes, at half speed for ten minutes and then at
its own speed. The saved speed setting is not changed. All campaigns of one
organisation share that organisation's speed and line limits. A caller ID that is
switched off, resting or at its daily cap is not dialled from.

**One call per dial.** If a carrier does not answer a dial request, the number is
marked failed and is not dialled again, there or through the other carrier,
because it may already be ringing. The stuck-call check leaves a call alone while
the carrier says it is live or cannot be asked, for up to four hours.

**Scheduled start.** "Create and start" with a future start time puts the job in
`scheduled`, and it starts at that time. Pressing Start before then runs it
immediately. "Save as draft" never starts by itself.

**Wallet billing.** Off by default. With `WALLET_BILLING_ENABLED=true`, each
finished call is charged to the wallet by the longest matching tariff, and
dialling stops at a zero balance. Wallets start at zero, so top up and set
tariffs before turning it on.

**Signing in.** Two steps for everyone: a name and access code (or the
administrator's password), then six digits from an authenticator app. The first
sign-in shows a QR code to link the app. Six wrong tries lock the account for 15
minutes. Lost phone: "Lost phone" on the People page (`/people`), "Reset two-step
sign-in" on the person's record in `/admin`, or `python manage.py reset_2fa <name>`
on the server. New access codes have 8 characters; older 5-character ones work
until replaced. `MFA_REQUIRED=false` asks only people who already linked an app.
Access keys (`ivrk_`) are for the API only and no longer open the portal.

**Help and support chat.** "Help" in the menu has a chat with the company, contact
details and common questions. Administrators answer under `/admin`, Support chat.
`/contact` shows the contact details without signing in. Set `SUPPORT_EMAIL`,
`SUPPORT_PHONE` and `SUPPORT_HOURS`.

**Email and Telegram.** Off until set in `IVR/.env` (`EMAIL_HOST` and the rest;
`ALERT_TELEGRAM_BOT_TOKEN`, `ALERT_TELEGRAM_CHAT_ID`). Telegram gets job started,
paused, stopped and finished, payments and support messages. Email carries support
messages and answers, payment receipts, and job results to whoever created the job.
Check both with `python manage.py send_test_message --to you@example.com`.

**Online top-ups.** Owners pay from the Wallets page on the payment company's own
page; credit is added only by that company's signed message. Set
`PAYMENT_PROVIDER` to `stripe` or `paystack` with its keys, and give the company
the webhook address `PUBLIC_BASE_URL/api/v1/payments/webhook/<provider>/`. Not yet
tried with a real payment account.

**Attack protection.** nginx limits sign-in and request rates per visitor; pages
carry a content policy that blocks foreign scripts; the API description
(`/api/docs/`) needs a sign-in.

**Speed.** Screens download when first opened, text is compressed and built files
are cached. One organisation may make 3,000 API requests a minute
(`API_RATE_ORG`), up from 600, which a dozen idle screens could use up.

**Alerts and backups.** On the server, `IVR/deploy/monitor.sh` checks the site,
webhook, services, disk and backup age every five minutes and sends a message
when something breaks or recovers; put a Telegram bot or a Slack/Discord webhook
in `/etc/ivr-monitor.env`. `IVR/deploy/backup-daily.sh` writes a verified
database backup each night to `/root/ivr-backups`, copies recordings, uploads and
prompts to `files/` beside it (needs `rsync`), and keeps two weeks. It runs on
the same server, so also copy backups elsewhere (`BACKUP_REMOTE`) and use an
outside uptime service.

**Live updates.** While a tab is visible, call, campaign, contact list, flow,
number, wallet and admin list screens fetch fresh data every 5 seconds
(`client/src/lib/live.ts`); Jobs uses 4 seconds and Active Jobs 2. Screens with
an editable form do not. The campaign live screen also uses a websocket, which
accepts both API keys and name-and-code sign-ins.

**Calling hours.** A job made with Create Job reads each number's country and
timezone from the number itself, so its calling window, and the holidays that
block it, are the called person's. US numbers are also held to 08:00-21:00 local
time. US toll-free numbers have no location and use Central time, in Create Job
and in contact list imports; a database migration corrects toll-free contacts
imported earlier. Jobs created before calling hours followed the number keep
their old values.

**Spoken text on Telnyx.** English messages are sent with the voice `woman` and
accent `en-US`, set in `IVR/apps/ivr/renderers.py`.

**Recordings.** Twilio and Telnyx recordings are copied into the platform's own
storage, which is what the CDR's play button streams. For Telnyx calls whose
recording was not copied, run `python manage.py copy_telnyx_recordings`.

The administration portal at `/admin` uses the same design; its home page shows
headline figures and bar charts built from the record counts. On a phone it has a
bottom bar with Home, People, Campaigns and More.

To look at the UI without a backend, run `npm run demo` in `client/`.
`client/mock/upstream.mjs` is a fixture server with fake data.

---

## Running it

### Backend

```bash
cd IVR
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                            # fill in SECRET_KEY, PHONE_HASH_PEPPER

python manage.py makemigrations                 # models are the source of truth
python manage.py migrate
python manage.py bootstrap_org --name "Dev" --slug dev --email dev@local
python manage.py runserver
```

`bootstrap_org` prints an `ivrk_…` API key **once**. Keep it — you cannot look
it up again.

Or bring the whole stack up:

```bash
docker compose -f IVR/deploy/docker-compose.yml up
```

Every container, including the database and Redis, starts again by itself after a server reboot.
`/readyz` shows whether the backend can reach both; `/bff/health` checks the portal only.

### Carriers

Telnyx needs four values in `IVR/.env`:

| Variable | What it is |
|---|---|
| `TELNYX_API_KEY` | API key from the Telnyx portal |
| `TELNYX_PUBLIC_KEY` | Public key used to verify Telnyx webhooks |
| `TELNYX_ACCOUNT_SID` | Telnyx account (user) ID |
| `TELNYX_CONNECTION_ID` | TeXML Application ID |

`IVR/scripts/telnyx_setup.py`, run on the server, asks for the API key and
fills in these values.

The answering-machine detection timeout is converted from seconds to the
milliseconds Telnyx expects.

Toll-free (+1 8xx) destinations are routed to `TOLL_FREE_PROVIDER`
(default `telnyx`) and never to Twilio. This routing and the Telnyx call path
have not yet been verified with a real call.

A menu or DTMF-collect step on Telnyx now sends a `<Redirect>` straight back
to its own callback right after `<Gather>`. Telnyx drops the setting that
makes an unanswered `<Gather>` call back on its own (Twilio supports it,
Telnyx does not), so without this a caller who presses nothing — or presses a
key the carrier's Gather happens not to report — was met with a silent
hangup instead of the flow's timeout or confirmation step.

### Frontend

```bash
cd client
cp .env.example .env    # SESSION_SECRET (32+ chars), IVR_API_BASE
npm install
npm run dev             # BFF :8787, Vite :5173
```

Open http://localhost:5173/admin/login and sign in with an administrator made by
`python manage.py create_admin --username you`.

### Adding a phone number

In the portal, open **Numbers**, type the number, choose the carrier and press
**Add number** (owner role). The number must already be yours at that carrier.

### Checks

`kombu` is pinned to 5.6.2 (5.7.0 needs redis-py 6.1 or later). CI runs the
backend only; it does not build or test the portal.

Through the web server, `/healthz` says the app is up and `/readyz` that it can
reach what it needs.

```bash
cd IVR    && pytest              # backend
cd client && npm run typecheck && npm test && npm run build
```

---

## Where to start reading

**Backend engineer:** [`docs/BACKEND-REQUIREMENTS.md`](./docs/BACKEND-REQUIREMENTS.md)
— the prioritised spec for what the portal needs, with suggested patches.

**Frontend engineer:** [`docs/FRONTEND-ARCHITECTURE.md`](./docs/FRONTEND-ARCHITECTURE.md)
— the portal's architecture and conventions.

**Either:** [`docs/API-GAPS.md`](./docs/API-GAPS.md) — the gap catalogue, plus
backend behaviour that will otherwise be mistaken for a frontend bug.
[`IVR/README.md`](./IVR/README.md) is the backend's own tour.

---

## ⚠️ Security note

`IVR/.env` is no longer tracked, but an old copy is still in the git history with
a `DJANGO_SECRET_KEY` and `PHONE_HASH_PEPPER`.

Both secrets should be rotated — but note that rotating
`PHONE_HASH_PEPPER` invalidates every stored `phone_hash`, which is what
suppression matching, cross-tenant DNC checks and erasure verification all run
on. Free on an empty database; **silently breaks DNC on a populated one**.

See [`docs/BACKEND-REQUIREMENTS.md`](./docs/BACKEND-REQUIREMENTS.md) §0.
