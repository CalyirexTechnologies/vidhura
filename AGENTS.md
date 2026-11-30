# AGENTS.md: set up, run and use Vidhura

**Vidhura is the AI business manager for small businesses.** One app runs billing, customers, marketing, ads on bills and the customer screen (the shop’s own offers and paying third-party brands), expenses and budgets, staff, stock and money for a café, restaurant, salon, gym or shop, with an AI manager that works from the business's own numbers. It speaks English, Hindi, Kannada and Telugu, and you can run it by voice.

No deployed URL: it runs locally from this repository. Everything below runs on one machine. A solo build.

**Fastest way to see what's special:** set it up (sections 1 to 3), then follow the **10-minute tour** in section 5.

---

## Why it matters

A small business owner is the manager, the cashier, the marketer and the accountant at once. They juggle a billing app, WhatsApp, a notebook, a spreadsheet for the CA and a pile of paper bills, and they have no time to read their own numbers. Vidhura puts all of it in one place and adds a manager that watches the numbers and acts on them.

**The strongest features**
1. **Voice that runs the shop, with the answers on screen.** Talk to Focus (or type) and the screen beside the orb shows what it found and what it is about to do: today's sales, the bill being made and paid, a campaign's reach, who hasn't agreed to receive offers, the checklist. It asks a customer's permission before adding them to offers, and nothing changes until the person says yes. 154 of the app's write actions work by voice. Try it: `/focus`.
2. **CCTV that understands the floor, and camera management.** An edge box at the shop turns CCTV into table visits (sat, ordered, paid, left) and service timings matched to the bills; any camera, phone or test video can send a still to an AI that flags tables to clean, queues and dress-code breaks, raising alerts and to-dos. Cameras are managed per outlet with who-can-see-what and evidence kept only for alerts. No faces, no video stored. Try it: `/app/cameras`.
3. **Recommendations and marketing from what customers actually bought.** Audiences come from purchase history: regulars, top spenders, people slipping away or lapsed, customers of a particular item, birthdays, loyalty members. Vidhura suggests what to run, writes the WhatsApp, email or Instagram copy from real menu prices, sends only to people who agreed, measures who came back and what they spent, and checks every campaign against the marketing budget. Try it: `/app/marketing`, or ask Focus `Plan a WhatsApp offer for Tiramisu this afternoon`.
4. **Ads on the customer screen and on every bill.** The shop's own offers and partner brands appear on the customer-facing screen, the printed bill, the bill page and the WhatsApp bill picture; the owner approves each partner ad and sees what it earns. Try it: `/app/ads`, `/app/display`, and any bill's link.
5. **Inventory in detail.** Recipes use up stock as items sell; stock levels, suppliers, purchases and receiving, wastage, stock counts, low-stock alerts, reorder suggestions and purchase orders, with Focus answering "what's running low?". Try it: `/app/inventory`.
6. **End to end, in one place.** A sale goes from voice or the counter to payment (cash, UPI QR, card, udhaar), a GST-correct bill, a WhatsApp or email bill with points and an ad, the customer's rating, the daily report and hourly pulse, and the CA's accounts pack, with budgets, staff, to-dos and the audit log around it. The 10-minute tour in section 5 walks the whole path.

Also built: GST-correct billing (CGST/SGST or IGST by place of supply, the right rates per business type); expenses read from photos of bills; budgets for marketing and every other spend; staff roles, attendance and pay; per-business data isolation in Postgres with row-level security; every AI and messaging call metered as credits; an audit log that can't be edited; English, Hindi, Kannada and Telugu.

**Economic impact**
- **Time back for the owner.** Bills, GST, reports, the daily summary and the CA pack happen as a side effect of selling.
- **Revenue from repeat customers.** Consented campaigns, loyalty points and reviews bring people back, and the app shows the result in rupees.
- **New income.** Partner ads on bills and the customer screen earn the shop money from every bill it already prints.
- **Pay for what you use.** AI and messaging are prepaid credits (1 credit = ₹1), so a small shop never gets a surprise bill.


---

## Vidhura's AI team

Eight AIs work as one manager. Every AI call is metered as credits, limited by the signed-in person's role, and written to the audit log. Anything that changes data waits for a yes.

| AI | Its job | Runs on | Try it |
|---|---|---|---|
| **Focus** | The voice manager: bills, payments, sending bills, campaigns, tasks and questions, by voice or typing. 154 of 230 write actions, each only after a yes | OpenAI Realtime (voice); typed requests use Ask Vidhura's models | `/focus` |
| **Ask Vidhura** | The analyst: answers from the business's own records; turns a sentence, a photo or an Excel sheet into drafts to approve | Claude on Amazon Bedrock, OpenAI as backup | `/app/ai` |
| **Bill Reader** | Reads photos of paper bills into expenses and stock purchases to check | Vision model | `/app/bills` |
| **Campaign Writer** | Writes WhatsApp and email offers and Instagram posts from real prices; sends only to customers who agreed; measures who came back | Text model | `/app/marketing`, or ask Focus |
| **Camera AI** | Reads a still from any camera: tables to clean, queues, hygiene and dress-code breaks. No faces | Vision model | `/app/cameras` → Live |
| **Edge CCTV** | Person detection at the shop turns CCTV into table visits and service timings next to the bills; video never leaves the shop | Frigate on an NVIDIA Jetson | `/app/cameras` → CCTV (needs the edge box) |
| **Setup Guide** | Sets up a new business by voice, finding it on Google | OpenAI Realtime, Google Places | `/onboarding` |
| **Manager's Watch** | The Home brief, suggestions, the daily report and the hourly store pulse | The business's own numbers | `/app` (Home) |

## Feature map

| Feature | What it does | Where |
|---|---|---|
| **Focus** | Voice manager: sells, takes payment, sends bills, plans campaigns, adds tasks, answers questions, with visual cards beside the orb | `/focus`, or the orb in the app |
| **Ask Vidhura** | Typed AI: answers from the business's data; turns a sentence, a photo or an Excel sheet into drafts to save | `/app/ai` |
| **Home brief** | Today's numbers, what needs the owner now, AI suggestions | `/app` |
| **Sell counter** | Billing with GST, discounts, split payments, UPI QR, cash, card, udhaar; print or send the bill | `/app/sell` |
| **Smart bills** | The bill as a WhatsApp picture and an email, a public bill page with points, ad and rate-your-visit | `/b/<token>`, `/r/<token>` |
| **Orders** | The day's bills, open and held bills, refunds and voids | `/app/orders` |
| **Tables and kitchen** | Table board, orders by table, kitchen tickets and kitchen screen, cleaning between guests | `/app/floor-board`, `/app/kitchen` |
| **Customers** | Customer list, consent, segments, udhaar (credit), messages | `/app/customers` |
| **Marketing Studio** | WhatsApp and email campaigns, offers and codes, Instagram posts, results | `/app/marketing` |
| **Loyalty and reviews** | Points, referrals, private feedback, Google reviews | `/app/loyalty` |
| **Cameras** | CCTV edge analytics (table visits and service timings) and AI frame checks (cleaning, queues, dress code) | `/app/cameras` |
| **Stock and purchases** | Stock, recipes, suppliers, purchase orders, wastage, low-stock alerts | `/app/inventory` |
| **Bill upload** | Drop in paper bills; each becomes an expense or a stock purchase to check | `/app/bills` |
| **Money** | Expenses, profit and loss, GST summary, the CA accounts pack | `/app/money` |
| **Budgets** | A monthly spending limit for each group of spend: marketing, ingredients and supplies, rent, salaries, utilities, packaging, repairs, admin. Connected everywhere: every campaign shows what it costs against the marketing budget and an over-budget send waits for the owner's "send anyway"; an expense that takes its group over budget is flagged; Focus and Ask Vidhura say the budget line, answer "how much of my marketing budget is left?" and set budgets ("set the marketing budget to ₹15,000 a month"); Home, the daily report and the hourly pulse list groups over budget | `/app/money` → Profit → **Set budgets** |
| **Reports** | Sales, items, staff, customers, tax; the daily report and the hourly store pulse by email | `/app/reports`, Settings → Reports |
| **Team and roles** | Owner, manager and team-member roles, permissions, shifts, attendance, PINs for counter devices | `/app/settings/team`, `/app/attendance` |
| **To-dos and checklists** | Opening and closing checklists, proof photos, one-off tasks | `/app/todo` |
| **Licences and renewals** | FSSAI and other licences with renewal reminders | `/app/settings/licences` |
| **Ads** | The business's own offers and partner ads on bills and the customer screen | `/app/ads` |
| **Customer screen** | A second screen facing the customer: items, total, UPI QR, ads | `/app/display` |
| **Table menu** | The menu a guest opens by scanning the code on their table | `/m/<token>` |
| **Voice sign-up** | Set up a new business by voice or by typing, with a Google search for the shop | `/onboarding` |
| **Credits** | Prepaid AI and messaging credits, with what each feature used | `/app/settings/credits` |
| **Audit log** | Every change, who made it and when | `/app/settings/audit` |

---

## Every feature, by area

Names in **bold** are what the sidebar shows for the café (a salon or shop sees its own words, such as Clients or Products).

- **Home** (`/app`): today's sales against yesterday and last week, targets, what needs attention now, reviews, AI suggestions, the AI brief.
- **Sell** (`/app/sell`): dine-in, takeaway and counter bills; tables; items with add-ons and notes; discounts, with a manager PIN above the cashier's limit; hold and recall bills; split payments by cash, UPI QR, card and udhaar; GST worked out per item (CGST/SGST or IGST by place of supply); round-off; token numbers; print, WhatsApp or email the bill; the customer screen follows along.
- **Orders** (`/app/orders`): the day's bills by type, open and held bills, refunds and voids with reasons (a cashier can void their own bill only for a few minutes).
- **Menu** (`/app/catalog`): items, categories, add-ons, prices, GST rates and HSN/SAC codes, sold-out switches, import from a sheet.
- **Tables** (`/app/floor-board`): floors, tables and seats; seat guests, take the order, move or join tables, see guests off, cleaning between guests; a QR menu for each table (`/m/<token>`).
- **Kitchen** (`/app/kitchen`): kitchen tickets (KOT) from every order, preparing and ready, for a kitchen screen.
- **Guests** (`/app/customers`): every customer with visits and spend; consent to offers; segments; udhaar (credit) and wallet; WhatsApp and email messages from saved templates, with delivery ticks; duplicates caught by number and by spelling.
- **Marketing** (`/app/marketing`): overview and opportunities; the Studio, where Vidhura writes offers and posts; WhatsApp and email campaigns to customers who agreed, with reach, who is left out and why, and results (who came back, bills, revenue); offers and codes; the email list with one-tap unsubscribe; Instagram posts as drafts.
- **Loyalty & reviews** (`/app/loyalty`): points rules, members, private feedback after each visit (`/r/<token>`), Google reviews.
- **Ads** (`/app/ads`): the shop's own offers and partner brands on bills and the customer screen, owner approval, views and what partner ads earn.
- **Customer screen** (`/app/display`): the bill being made, the total, the UPI QR and ads, on a second screen facing the customer.
- **Stock** (`/app/inventory`): overview, stock levels, recipes that use up stock as items sell, suppliers, purchases and receiving, wastage, stock counts, reorder suggestions and purchase orders.
- **Upload bills** (`/app/bills`): photos of paper bills read by AI into expenses or stock purchases, each checked before saving.
- **Expenses & profit** (`/app/money`): expenses, approvals, staff claims, petty cash, regular bills, profit and loss, **budgets** for marketing and every other kind of spend, the GST summary and the CA accounts pack.
- **Reports** (`/app/reports`): sales, items and profit per item, staff, customers, tax and tables.
- **Attendance** (`/app/attendance`): today's team, clock-in with a selfie, the weekly rota, leave, pay and commissions.
- **To-do** (`/app/todo`): opening and closing checklists, one-off tasks with a person and a due time, proof photos, the on-time score.
- **Cameras** (`/app/cameras`): overview, live AI checks from any camera or test video, CCTV edge analytics (table visits and service timings), alerts with acknowledge or false alarm, history, camera setup with dress-code rules.
- **Ask Vidhura** (`/app/ai`) and **Focus** (`/focus`): see "Vidhura's AI team" above.
- **Settings:** Business (profile, GSTIN), Locations, Modules (switch tools on or off), Devices (counter PIN screens), WhatsApp (link the business number), Billing (payment methods, UPI ID, bill footer, WhatsApp and email bills), **Daily report** (evening report and hourly store pulse by email), Team, Roles (custom roles and permissions), Checklists, Licences & renewals, **Credits & usage**, Audit log.
- **Sign-in:** a one-time code (shown on screen in development), PIN sign-in on counter devices, and an optional limit to listed numbers.
- **Languages:** English, Hindi, Kannada and Telugu, on screen and by voice.
- **Business types:** café, restaurant, salon, gym, retail and others, each with its own words, tax rates and starter menu.

## 1. Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Docker (Desktop or Engine with Compose v2) | 24+ | Postgres 17 and Redis 7 for development |
| Python | 3.13 | The API (Django 5.2 LTS, Django REST Framework) |
| Node.js | 24 (npm 11) | The web app (SvelteKit 3, Svelte 5, Tailwind 4) |
| Git | any | Cloning |
| Chrome or Edge | optional | Only to turn bills into WhatsApp pictures (without it a PDF is sent instead) |

Ports used: **Postgres 5440**, **Redis 6379**, **API 8000**, **web 5173**.

## 2. Environment variables

Copy `backend/.env.example` to `backend/.env`. With the defaults it runs fully on this machine: sign-in codes are shown on screen, and messages are kept as previews in the app instead of being sent. Only `DJANGO_SECRET_KEY` must be set.

| Variable | Needed? | What it does, and what happens without it |
|---|---|---|
| `DJANGO_SECRET_KEY` | **Yes** | Any long random string: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DJANGO_DEBUG` | Yes (`true`) | Development mode. Sign-in codes are shown on screen only in this mode |
| `DJANGO_ALLOWED_HOSTS` | Yes | `localhost,127.0.0.1` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Yes (defaults work) | The app's database role. It is not a superuser, so row-level security always applies |
| `DB_PLATFORM_USER`, `DB_PLATFORM_PASSWORD` | Yes (defaults work) | A read-only role for cross-business reports and the background workers |
| `OTP_DEV_ECHO` | Yes (`true`) | Sign-in codes are filled in on screen instead of sent |
| `OPENAI_API_KEY` | **For AI** | Focus voice (OpenAI Realtime) and typed AI (as the backup to Bedrock). Without it Focus and Ask Vidhura reply "I can't reach the AI right now"; everything else works |
| `AI_REGION`, `AI_MODEL`, `AI_FAST_MODEL` + standard AWS credentials | Optional | Claude on Amazon Bedrock for typed AI. Without AWS credentials typed AI uses the OpenAI backup |
| `GOOGLE_PLACES_API_KEY` | Optional | Finding the shop on Google during sign-up. Without it, sign-up asks for the details by hand |
| `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY`, `CASHFREE_ENV=sandbox` | Optional | UPI QR codes at the counter (sandbox). Without them cash, card and udhaar still work |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional | Sending email (bills, daily report, campaigns) through Gmail. Without them emails are kept as previews in the app |
| `WHATSAPP_PROVIDER`, `WHATSAPP_BRIDGE_URL`, `WHATSAPP_BRIDGE_TOKEN`, `WHATSAPP_ALLOW_ONLY` | Optional | Sending WhatsApp through a linked phone (`whatsapp-bridge/`). Without them WhatsApp messages are kept as previews in the app |
| `FRIGATE_URL` | Optional | The CCTV edge box at the shop. Without it the CCTV tab shows the camera as offline; AI frame checks still work from a phone camera or a test video |
| `LOGIN_ALLOW_ONLY` | Leave empty | Limits sign-in to listed mobile numbers. **Empty lets the test logins below work** |
| `WEB_URL` | Optional | The app's public address, used in links inside messages |

The AI features need one OpenAI key. If one is provided with this submission (in `backend/.env.example`), it has a small spending limit.

## 3. Install, seed and start

Commands are shown for macOS/Linux. On Windows create the venv with `py -3.13 -m venv .venv` and use `.venv\Scripts\python` instead of `.venv/bin/python`.

```bash
# 0. From the repository root
docker compose -f infra/docker-compose.dev.yml up -d --wait # Postgres on 5440, Redis on 6379; creates the app roles

# 1. API: http://127.0.0.1:8000  (API schema: http://127.0.0.1:8000/api/schema/)
cd backend
python3.13 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                                         # then set DJANGO_SECRET_KEY (and OPENAI_API_KEY for AI)
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo                         # two businesses (a café and a salon), staff and logins
.venv/bin/python manage.py seed_sales                        # customers and about 60 days of bills (about 2 minutes)
.venv/bin/python manage.py seed_money                        # expenses, regular bills, budgets (before seed_stock)
.venv/bin/python manage.py seed_stock                        # stock, suppliers, recipes, purchases
.venv/bin/python manage.py seed_team                         # this week's shifts and today's clock-ins
.venv/bin/python manage.py seed_restaurant                   # menu, recipes and table history for the café
.venv/bin/python manage.py seed_extras                       # loyalty, campaigns, cameras, reviews, pay
.venv/bin/python manage.py seed_licences                     # licences and renewal reminders
.venv/bin/python manage.py demo_refresh                      # bills up to now, today's attendance
.venv/bin/python manage.py runserver 127.0.0.1:8000

# 2. Web app: http://127.0.0.1:5173  (it sends /api to the API on 8000)
cd web
npm install
npm run dev -- --host 127.0.0.1
```

**Workers (optional, each in its own terminal, from `backend/`):**

```bash
.venv/bin/python manage.py demo_live --until 22:00          # keeps the café trading: guests, orders, payments (never sends messages)
.venv/bin/python manage.py run_schedule --loop 5 --no-whatsapp   # daily report, hourly store pulse, campaign emails
.venv/bin/python manage.py run_frigate --loop 5             # only with a CCTV edge box (FRIGATE_URL)
```

The WhatsApp bridge (`whatsapp-bridge/`, `npm install && node server.js`) needs a real phone to link by QR code, so it is not part of a fresh setup. Without it, WhatsApp messages appear in the app as previews.

**Check it works:** open http://127.0.0.1:5173, sign in as Nisha (below), and Home shows today's sales for Morning Mist Café.

## 4. Test logins

Sign in at http://127.0.0.1:5173/login with a phone number. The six-digit code is **filled in on screen** (development mode), so no phone is needed.

| Who | Phone | Role | Business |
|---|---|---|---|
| Nisha Kamath | `9000010001` | **Owner** | Morning Mist Café (2 locations) |
| Ravi Kumar | `9000010002` | **Manager** (Koramangala only) | Morning Mist Café |
| Deepa N | `9000010003` | **Team member**, cashier (counter PIN `1234`) | Morning Mist Café |
| Meera Iyer | `9000020001` | **Owner** | Lotus Glow Salon & Spa |
| Anjali S | `9000020002` | **Team member**, stylist (counter PIN `2468`) | Lotus Glow Salon & Spa |
| Farah K | `9000020003` | **Team member**, front desk | Lotus Glow Salon & Spa |
| Kiran Shetty | `9000030001` | **Accountant** at both businesses (switch business from the menu) | Both |
| Any new number, e.g. `9000099001` | | **New owner**: goes through sign-up | Creates a new business |
| A customer | none | Opens the bill, rating, menu and offer links | Public pages, no sign-in |

## 5. Journeys to try end to end

**The 10-minute tour (signed in as Nisha, `9000010001`; the AI steps need `OPENAI_API_KEY`)**

On `/focus`, press **Type instead** to type (or **Begin** to talk). A browser without a microphone can type everything below.

1. **Home** (`/app`): today's sales against yesterday, what needs attention now, suggestions.
2. **Focus** (`/focus`), type: `Bill Table 3: two cappuccinos and a masala dosa`. A bill card appears and Focus asks to confirm. Type `yes`, then `cash`, then `yes, received`. The card shows the bill paid with GST.
3. Focus: `Plan a WhatsApp offer for Tiramisu this afternoon`. A campaign draft card shows the message, how many customers it reaches, who is left out because they haven't agreed, and what it costs against this month's marketing budget. Type `yes, save the draft`; nothing is sent.
4. Focus: `What's still pending on today's checklists?`, then `Add a task for Meena: clean the coffee machine by 4 pm today` → `yes`.
5. Focus: `How are sales today compared with yesterday, and what's selling best?`
6. **Ask Vidhura** (`/app/ai`): drop in an Excel sheet with name and phone columns; each row becomes a customer draft to save.
7. **Sell** (`/app/sell`): ring up a bill by hand, pay, then **Copy link** and open the customer's bill page in a private window (points, ad, rate your visit).
8. **Money** (`/app/money`): profit and loss with each group's spend against its **budget** (or ask Focus: `How much of my marketing budget is left?`); **Set budgets** to change the monthly limit for marketing or any other spend; the GST summary and the CA accounts pack.
9. **Cameras** (`/app/cameras` → Live): show a camera or play a test video and press **Check now**.
10. Sign in as **Farah** (`9000020003`): billing works, while prices and profit are refused by the API, for Focus too.

**A. Owner at the counter (Nisha, web)**
1. Sign in as `9000010001`. **Home** shows today's sales, what needs attention and suggestions.
2. **Sell** (`/app/sell`): pick Dine-in → Table 3, add two Cappuccinos and a Masala dosa, attach a customer, and take payment by **Cash** (or **UPI**: with Cashfree keys a QR appears; press **Customer paid (test)**).
3. On the receipt screen, **Send on WhatsApp** or **email** the bill (without WhatsApp/email set up, it is kept as a preview), then **Copy link**. Open that link in a private window: the customer's bill page with points, the ad and **Rate your visit**.
4. **Orders** (`/app/orders`): find the bill; refund it.
5. **Customers** → open a customer: visits, spend, consent, udhaar.
6. **Marketing Studio** (`/app/marketing`): create a WhatsApp offer for "everyone who agreed", see the reach and who is left out, save it as a draft; open an earlier campaign's results.
7. **Money** (`/app/money`): profit and loss, GST summary; download the **CA accounts pack**.
8. **Settings → Team**: roles and permissions; **Settings → Devices**: add a counter device (gives a link and QR for the PIN screen).

**B. Focus, the voice manager (needs `OPENAI_API_KEY` and a microphone)**
Open `/focus` (or tap the orb), allow the microphone, and say:
1. "Bill Table 3: two cappuccinos and a masala dosa" → it shows the bill card → "Yes" → "Cash" → "Yes, received".
2. "Send it on WhatsApp to 90000 07799" → "Yes". (Numbers not on the allow-list are held back and shown as held.)
3. "Plan a WhatsApp offer for Tiramisu this afternoon" → a draft card with reach → "Yes, save the draft".
4. "What's still pending on today's checklists?" → the checklist card.
5. "Add a task for Meena: clean the coffee machine by 4 pm" → "Yes" → "Mark it done".
6. "How are sales today compared with yesterday?" / "What's running low?"
Without a microphone (a headless browser), press **Type instead** on `/focus` and type the same sentences.

**C. Ask Vidhura (typed AI)** at `/app/ai`
1. "How did we do yesterday, and what sold best?"
2. Drop in an Excel sheet of customers (name, phone): each row becomes a draft; save them.
3. "Add an expense of ₹450 for milk, paid in cash": a draft to confirm.

**D. Manager and team members**
1. Ravi (`9000010002`): sees only Koramangala, can't see owner-only cameras or profit.
2. Farah (`9000020003`): front desk at the salon. Billing works; prices and profit are refused, by the screen and by the API.
3. Counter PIN: `seed_demo` prints a café counter device token. Open `http://127.0.0.1:5173/counter#link=<that token>`, pick Deepa and enter `1234`. (Or, as Nisha, **Settings → Devices** → add a counter and open its link.)

**E. Accountant** (`9000030001`): switch between the café and the salon; Money, GST summary, accounts pack.

**F. New business by voice or typing** (any new number, e.g. `9000099001`)
1. Sign in → sign-up. Search for the shop on Google (needs the Places key) or fill it in by hand.
2. Pick the kind of business (café, restaurant, salon, gym, retail, other), outlets, language and the tools to switch on.
3. Create it: you land on the new business's Home. With the OpenAI key, the whole sign-up can be done by voice.

**G. Customer touch points (no sign-in)**
- The bill page `/b/<token>` and **Rate your visit** `/r/<token>` (from journey A step 3).
- The **customer screen**: open `/app/display` on a second tab while billing on `/app/sell`; it shows each line, the total and the UPI QR.
- The **table menu** `/m/<token>`: from **Tables**, a table's QR code.
- Offer emails carry a tracked button `/c/<token>` and a one-tap unsubscribe `/u/<token>`.

**H. Cameras** (`/app/cameras`)
- **Live**: point a phone or laptop camera at a table, or play a test video, and press **Check now**. The AI reports tables in use or needing cleaning and any dress-code breaks (needs the OpenAI key). A test feed never changes real data.
- **CCTV**: with a Frigate edge box (`FRIGATE_URL`), the live frame, table visits and service timings next to the bills.

## 6. What's live, and what isn't yet

**Live and working end to end:**
- **WhatsApp** from the business's own linked number (bills as pictures, customer messages, campaigns), with delivery ticks.
- **Email** through Gmail: bills, the daily report, the hourly pulse, campaigns.
- **AI:** Claude on Amazon Bedrock and OpenAI (typed answers, drafts, bill reading, camera checks) and OpenAI Realtime voice for Focus.
- **CCTV:** a real IP camera through an NVIDIA Jetson running Frigate at the site, with table visits matched to bills.
- **Google Places** search during sign-up, GST-correct billing, credits metering and the audit log.

**What a reviewer should know:**
- **Data:** the businesses, menus, customers and history are created by the seed commands above, so every setup starts with the same rich data. GSTINs and PANs in it are placeholders.
- **Payments:** UPI runs on Cashfree's sandbox until the business finishes its KYC, so **Customer paid (test)** completes a UPI payment. A spoken "customer paid" is never taken as proof.
- **Sign-in codes** are filled in on screen in development; codes by WhatsApp and SMS are built in.
- **WhatsApp** goes through a linked phone (WPPConnect), not the WhatsApp Business API, and only to an allow-list unless the owner says "send anyway". A fresh setup without a linked phone keeps messages as previews; email without Gmail settings does the same.
- **AI** needs an OpenAI key in `backend/.env`.
- **Cameras:** the CCTV edge box isn't part of a fresh setup; AI camera checks work from any phone camera or video.
- **Partner ads:** approval, views and earnings work; the partner brands in the seed data are examples until brands sign up.
- **Not finished yet:** SMS (built, switched off), a short link in WhatsApp bill captions, customer messages in languages other than English, and a native-speaker review of the Hindi, Kannada and Telugu text.

## 7. Checks

```bash
cd backend && .venv/bin/python -m pytest -q     # about 440 tests: isolation, roles, sign-in, billing, GST, messaging, AI tools
cd web && npm run check                          # Svelte and TypeScript
```

## 8. Layout

```
backend/           Django 5.2 + DRF: tenancy (Postgres row-level security), sign-in, roles, billing, AI, messaging, metering
web/               SvelteKit 3 + Svelte 5 + Tailwind 4: the app in English, Hindi, Kannada and Telugu
infra/             Docker Compose for Postgres 17 and Redis 7, with the database roles
whatsapp-bridge/   Optional: sends WhatsApp through a linked phone
```

More: `FEATURES.md` (every feature, by area), `HONEST_NOTE.md` (what was built and reused), `EVIDENCE.md` (test results and live checks), `DEMO_SCRIPT.md` (the demo), `VIDEO.md` (the demo video).

---

## Legal notice

**Intellectual Property, Limited Use & Legal Notice:** This project and its associated code, designs, architecture, and concepts are provided strictly for the purpose of running, testing, and evaluating functionality and usability during the hackathon. No permission is granted to copy, reproduce, modify, redistribute, reverse-engineer, derive commercial products from, or otherwise exploit any part of the project for financial gain or purposes beyond the hackathon without prior written authorization.

By accessing, running, downloading, or using this project or its source code, you acknowledge and agree to these terms, to the extent permitted by applicable law. Any unauthorized use or breach may result in legal action, claims for financial damages, and other remedies available under applicable law. All intellectual property rights remain expressly reserved by the project owner.
