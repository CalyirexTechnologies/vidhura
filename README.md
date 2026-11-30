# Vidhura

*Intelligence that moves you forward. The AI business manager for every business.*

One app to run a whole business: billing, customers, marketing, ads on bills and the customer screen (the shop’s own and paying third-party brands), expenses and budgets, staff, stock and money, with an AI manager that works from the business's own numbers.

> **Intellectual Property, Limited Use & Legal Notice:** This project and its associated code, designs, architecture, and concepts are provided strictly for the purpose of running, testing, and evaluating functionality and usability during the hackathon. No permission is granted to copy, reproduce, modify, redistribute, reverse-engineer, derive commercial products from, or otherwise exploit any part of the project for financial gain or purposes beyond the hackathon without prior written authorization.
>
> By accessing, running, downloading, or using this project or its source code, you acknowledge and agree to these terms, to the extent permitted by applicable law. Any unauthorized use or breach may result in legal action, claims for financial damages, and other remedies available under applicable law. All intellectual property rights remain expressly reserved by the project owner.

## Scaler x Wispr Flow Hackathon, Round 2
Vidhura is our Round 2 build, an extension of our Round 1 idea, a voice-first AI business manager for small shops in India. The team is Shrikrishna Shiva Prasad and Swasthika Devadiga, Calyirex Technologies Private Limited.

The app code was written by the team on 21 and 22 November 2026. For Round 2 we added the one-command Docker setup (`docker-compose.yml`, the backend and web Dockerfiles, `backend/docker-entrypoint.sh` and `.env.example`), so the app starts with `docker compose up --build` and no keys.

Start it, open http://localhost:5173 and sign in with 90000 10001. The sign-in code fills itself in, so press **Verify and continue**. Without an OpenAI key, Focus voice and Ask Vidhura say AI is unavailable. Billing, udhaar, stock, expenses and reports work in full.

## For the judges
- [AGENTS.md](AGENTS.md): set up, run and use Vidhura (start here)
- [FEATURES.md](FEATURES.md): every feature, by area
- [HONEST_NOTE.md](HONEST_NOTE.md): what I built, what I reused, and data permissions
- [EVIDENCE.md](EVIDENCE.md): test results, live voice and screen tests, outputs on new data, integrations verified live, persistence
- [DEMO_SCRIPT.md](DEMO_SCRIPT.md): a 3-minute demo on fresh input

## Layout
```
backend/   Django 5.2 LTS + DRF: tenancy (Postgres RLS), sign-in, roles & permissions, audit, cost metering
web/       SvelteKit 3 + Svelte 5 + Tailwind 4: the app (English, Hindi, Kannada, Telugu)
infra/     Docker services for development (Postgres 17, Redis)
```

## Run it with one command (Docker)
You need only Docker Desktop. No secret keys and no `.env` file are needed: `docker-compose.yml` sets every value.

```bash
docker compose up --build
```

The first start takes a few minutes while it seeds the demo data (a café and a salon with about 60 days of bills). Then open **http://localhost:5173** and sign in with **90000 10001** (Nisha, owner of Morning Mist Café). In this setup the sign-in code is shown on screen; nothing is ever sent. Every login in the table below works.

AI features (Focus voice and Ask Vidhura) need an `OPENAI_API_KEY` in the backend's environment. Without it they say AI is unavailable, and everything else works. `.env.example` at the repo root lists every optional setting with placeholder values.

## Run it locally without Docker
You need Docker Desktop, Python 3.13 and Node 24.

```bash
# 1. Database and Redis (Postgres on port 5440)
docker compose -f infra/docker-compose.dev.yml up -d

# 2. API on http://127.0.0.1:8000
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env            # then set DJANGO_SECRET_KEY to a long random value
.venv/Scripts/python manage.py migrate
.venv/Scripts/python manage.py seed_demo      # two businesses (a café and a salon); prints the logins
.venv/Scripts/python manage.py runserver 127.0.0.1:8000

# 3. App on http://localhost:5173 (proxies /api to the LOCAL API only)
cd web
npm install
npm run dev
```

For realistic reports and AI answers, add about 60 days of trading history:

```bash
cd backend && .venv/Scripts/python manage.py seed_sales
```

The AI Manager uses Claude through Amazon Bedrock with your standard AWS credentials (`AI_REGION`, `AI_MODEL` to change them).

Sign in with any demo phone number. In development the OTP is shown on screen; nothing is ever sent.

| Person | Phone | What they see |
|---|---|---|
| Nisha Kamath | 90000 10001 | Owner, Morning Mist Café (2 locations) |
| Ravi Kumar | 90000 10002 | Manager, Koramangala only |
| Deepa N | 90000 10003 | Cashier (counter PIN 1234) |
| Meera Iyer | 90000 20001 | Owner, Lotus Glow Salon & Spa |
| Anjali S | 90000 20002 | Stylist / Therapist (counter PIN 2468) |
| Farah K | 90000 20003 | Front Desk, Lotus Glow |
| Kiran Shetty | 90000 30001 | Accountant at **both** businesses (use the business switcher) |

## Everyday commands
```bash
cd backend && .venv/Scripts/python -m pytest          # isolation, roles, sign-in, records (27 tests)
cd backend && .venv/Scripts/ruff check .
cd backend && .venv/Scripts/python manage.py cost_report --days 30   # what each business cost us (spec §18)
cd web && npm run check                                # Svelte + TypeScript

# After changing the API: regenerate the schema and the web app's types
cd backend && .venv/Scripts/python manage.py spectacular --file ../web/src/lib/api/openapi.yaml
cd web && npm run api:types
```

## Rules that keep this product safe
- **Every business table is a `TenantModel`.** Row-level security is applied automatically after `migrate`, and `tests/test_isolation.py` fails if any model escapes it. The app's database role can never bypass row-level security.
- **Every API view uses `AppViewMixin`** and declares the permission each action needs. A view that forgets is denied.
- **Every paid provider call goes through `metering.record_cost()`.** Clients see credits, never costs.
- **Audit log, cost events and credit entries are append-only.** The database refuses edits and deletes.

## SvelteKit 3 notes (it differs from SvelteKit 2)
- `svelte.config.js` is gone: configuration is passed to `sveltekit({...})` in `vite.config.ts`.
- `$lib` is gone: import with `#lib/...` (package.json `imports`), with an explicit `.ts` extension for TS modules, e.g. `#lib/state.svelte.ts`.
- `$app/stores` is gone: use `$app/state`. `goto(url, { replace: true })` replaces `replaceState`.
- `tsconfig.json` extends `$app/tsconfig`.
- `openapi-typescript` needs TypeScript 5, so `npm run api:types` runs it through `npx` with its own TypeScript. The project stays on TypeScript 6.
