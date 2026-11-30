# Vidhura: every feature

**Vidhura is the AI business manager for small businesses.** One app runs billing, customers, marketing, ads on bills and the customer screen (the shop's own offers and paying third-party brands), expenses and budgets, staff, stock and money for a café, restaurant, salon, gym or shop. An AI manager works from the business's own numbers, by voice or by typing, in English, Hindi, Kannada and Telugu.

How to set it up and try each feature: [AGENTS.md](AGENTS.md). The demo: [VIDEO.md](VIDEO.md). The slides: `Vidhura-slides.pdf`.

## What stands out
1. **Voice that runs the shop, with the answers on screen.** Focus listens or reads what you type, and the screen beside it shows what it found and what it is about to do: sales, the bill being made and paid, a campaign's reach and who hasn't agreed to offers, the checklist. It asks a customer's permission before adding them to offers. Nothing changes until the person says yes. 154 of the app's 230 write actions work by voice, each within the person's role and written to the audit log.
2. **CCTV that understands the floor.** An NVIDIA Jetson running Frigate at the shop turns CCTV into table visits (sat, ordered, paid, left) and service timings matched to the bills. Any camera, phone or video can send a still to an AI that flags tables to clean, queues, hygiene and dress-code breaks, raising alerts and to-dos. No faces, no video stored.
3. **Marketing from what customers actually bought.** Audiences from purchase history (regulars, top spenders, slipping away, lapsed, buyers of an item, birthdays, loyalty members). Copy written from real menu prices, sent only to people who agreed, measured by who came back and what they spent, and checked against the marketing budget.
4. **Ads on the customer screen and every bill.** The shop's own offers and paying third-party brands on the customer screen, the printed bill, the bill page and the WhatsApp bill picture; the owner approves each partner ad and sees what it earns.
5. **Inventory in detail.** Recipes use up stock as items sell; suppliers, purchases and receiving, wastage, counts, low-stock alerts, reorder suggestions and purchase orders.
6. **End to end.** From voice or the counter to payment, a GST-correct bill, a WhatsApp or email bill with points and an ad, the customer's rating, the daily report, the hourly pulse and the CA's accounts pack.

## The AI team
| AI | What it does | Runs on |
|---|---|---|
| **Focus** | The voice manager: bills, payments, sending bills, campaigns, tasks, questions; visual cards beside the orb; a yes before any change | OpenAI Realtime; typed requests on Claude/OpenAI |
| **Ask Vidhura** | The analyst: answers from the business's records; turns a sentence, a photo or an Excel sheet into drafts to approve | Claude on Amazon Bedrock, OpenAI as backup |
| **Bill Reader** | Reads photos of paper bills into expenses and stock purchases | Vision model |
| **Campaign Writer** | Writes WhatsApp, email and Instagram offers from real prices | Text model |
| **Camera AI** | Reads a still from any camera: cleaning, queues, hygiene, dress code | Vision model |
| **Edge CCTV** | Table visits and service timings next to the bills | Frigate on an NVIDIA Jetson |
| **Setup Guide** | Sets up a new business by voice, finding it on Google | OpenAI Realtime, Google Places |
| **Manager's Watch** | The Home brief, suggestions, the daily report, the hourly store pulse | The business's own numbers |

## Sell and serve
- **Sell counter:** dine-in, takeaway and counter bills; items with add-ons and notes; discounts, with a manager PIN above the cashier's limit; hold and recall bills; split payments by cash, UPI QR, card and udhaar; round-off; token numbers; print, WhatsApp or email the bill.
- **GST:** CGST/SGST or IGST by place of supply, the right rates per business type (for example 5% for restaurants, salons and gyms), HSN/SAC codes, tax invoices and bills of supply, the GST summary.
- **Smart bills:** the bill as a picture on WhatsApp and in an email, and a bill page with the GST invoice, loyalty points, rate-your-visit and an ad.
- **Orders:** the day's bills by type, open and held bills, refunds and voids with reasons (a cashier can void their own bill only for a few minutes).
- **Menu:** items, categories, add-ons, prices, GST rates and HSN/SAC codes, sold-out switches, import from a sheet.
- **Tables and kitchen:** floors, tables and seats; seat guests, take the order, move or join tables, cleaning between guests; kitchen tickets and a kitchen screen; a QR menu for each table.
- **Customer screen:** the bill being made, the total, the UPI QR and ads, on a second screen facing the customer.

## Grow
- **Customers:** visits and spend, consent to offers, segments, udhaar (credit) and wallet, WhatsApp and email messages from templates with delivery ticks, duplicates caught by number and by spelling.
- **Marketing Studio:** opportunities; WhatsApp and email campaigns with reach, who is left out and why, and results; offers and codes; the email list with one-tap unsubscribe; Instagram posts as drafts; every campaign checked against the marketing budget, with over-budget sends waiting for the owner's "send anyway".
- **Loyalty and reviews:** points rules, members, private feedback after each visit, Google reviews.
- **Ads:** the shop's own offers and partner brands on bills and the customer screen, owner approval, views and earnings.

## Run the business
- **Stock:** stock levels, recipes, suppliers, purchases and receiving, wastage, counts, reorder suggestions and purchase orders.
- **Upload bills:** photos of paper bills read by AI into expenses or stock purchases, each checked before saving.
- **Expenses and profit:** expenses, approvals, staff claims, petty cash, regular bills, profit and loss, the GST summary, the CA accounts pack.
- **Budgets:** a monthly limit for each group of spend (marketing, supplies, rent, salaries, utilities, packaging, repairs, admin), connected to campaigns, expenses, Focus, Home, the daily report and the hourly pulse.
- **Reports:** sales, items and profit per item, staff, customers, tax, tables; the evening report and hourly store pulse by email.
- **Attendance and pay:** today's team, selfie clock-in, the weekly rota, leave, pay and commissions.
- **To-dos and checklists:** opening, closing and cleaning checklists, one-off tasks with a person and a due time, proof photos, the on-time score.
- **Cameras:** live checks, CCTV analytics, alerts with acknowledge or false alarm, history, camera setup with dress-code rules and who can see each camera.
- **Licences and renewals:** FSSAI and other licences with reminders on the to-do list.

## Platform
- **Roles and permissions:** owner, manager, team member, accountant and custom roles; PIN sign-in on counter devices; sign-in by one-time code; an optional limit to listed mobile numbers.
- **Every business sealed off:** Postgres row-level security on every business table; the app's database role can't bypass it.
- **Audit log:** every change, who made it and when; it can't be edited or deleted.
- **Credits:** AI and messaging are prepaid credits (1 credit = ₹1), metered per call, with usage per feature.
- **Languages:** English, Hindi, Kannada and Telugu, on screen and by voice.
- **Business types:** café, restaurant, salon, gym, retail and others, each with its own words, tax rates and starter menu.
- **Multiple outlets:** one business with several locations, each with its own address and GSTIN.
- **Integrations:** WhatsApp from the business's own number, Gmail, Claude on Amazon Bedrock, OpenAI and OpenAI Realtime, Google Places, Cashfree UPI, Frigate on an NVIDIA Jetson.

## Under the hood
- **Backend:** Django 5.2 LTS and Django REST Framework, an OpenAPI schema for every endpoint.
- **Web app:** SvelteKit 3, Svelte 5 and Tailwind 4, typed from that schema.
- **Data:** PostgreSQL 17 with row-level security, Redis 7.
- **Tests:** 446 backend tests pass (isolation, roles, sign-in, billing, GST, messaging, budgets, AI tools), with a clean type check.
